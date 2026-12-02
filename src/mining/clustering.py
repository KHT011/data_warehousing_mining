import pickle
import time
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.cluster import MiniBatchKMeans,KMeans
from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
from sklearn.impute import SimpleImputer
from sklearn.metrics import silhouette_score,adjusted_rand_score
from utils.common import atomic_json,utcnow
from etl.load import connect


def warehouse_user_features(cfg):
    """Return one row per rating-active user, with fractionally allocated genre shares."""
    with connect(cfg,read_only=True) as con:
        frame=con.execute('''SELECT user_key,count(*) rating_count,avg(rating) mean_rating,stddev_pop(rating) rating_std,
         date_diff('day',min(rating_timestamp),max(rating_timestamp)) activity_span_days FROM FactRatings GROUP BY user_key ORDER BY user_key''').fetchdf()
        genre=con.execute('''SELECT user_key,genre_name,sum(allocation_weight)/max(rating_count) proportion
         FROM FactRatings JOIN BridgeMovieGenre USING(movie_key) JOIN DimGenre USING(genre_key)
         JOIN (SELECT user_key,count(*) rating_count FROM FactRatings GROUP BY user_key) counts USING(user_key)
         GROUP BY user_key,genre_name''').fetchdf()
    wide=genre.pivot(index='user_key',columns='genre_name',values='proportion').fillna(0).add_prefix('genre_')
    frame=frame.join(wide,on='user_key').fillna(0)
    if not np.allclose(frame[wide.columns].sum(axis=1),1): raise ValueError('Genre proportions do not reconcile')
    frame['log_rating_count']=np.log1p(frame.rating_count)
    return frame


def run(cfg):
    frame=warehouse_user_features(cfg)
    features=['log_rating_count','mean_rating','rating_std','activity_span_days']+list(frame.filter(regex='^genre_').columns)
    imputer=SimpleImputer(strategy='median');scaler=StandardScaler();standardized=scaler.fit_transform(imputer.fit_transform(frame[features]))
    pca=PCA(n_components=.95,svd_solver='full')
    x=pca.fit_transform(standardized)
    seed=cfg['project']['seed'];rng=np.random.default_rng(seed);sample=np.sort(rng.choice(len(x),min(cfg['mining']['silhouette_sample_limit'],len(x)),replace=False));scores=[];models={}
    for k in cfg['mining']['cluster_k_values']:
        if k>=len(x): continue
        t=time.perf_counter();model=MiniBatchKMeans(n_clusters=k,batch_size=4096,n_init=3,random_state=seed);labels=model.fit_predict(x);seconds=time.perf_counter()-t
        alternate=MiniBatchKMeans(n_clusters=k,batch_size=4096,n_init=3,random_state=seed+1).fit_predict(x)
        score=float(silhouette_score(x[sample],labels[sample])) if 1<len(np.unique(labels[sample]))<len(sample) else None
        scores.append({'k':k,'inertia':float(model.inertia_),'seconds':seconds,'silhouette':score,'silhouette_sample':len(sample),'seed_stability_ari':float(adjusted_rand_score(labels,alternate)),'sizes':{str(i):int((labels==i).sum()) for i in range(k)}});models[k]=(model,labels)
    if not scores:raise ValueError('Not enough users to cluster')
    best=max(scores,key=lambda s:s['silhouette'] if s['silhouette'] is not None else -2)
    model,labels=models[best['k']];frame['cluster']=labels
    # Fit both algorithms on exactly the same users for the timing comparison.
    t=time.perf_counter();ordinary=KMeans(n_clusters=best['k'],n_init=3,random_state=seed).fit(x[sample]);ordinary_seconds=time.perf_counter()-t
    t=time.perf_counter();small=MiniBatchKMeans(n_clusters=best['k'],batch_size=4096,n_init=3,random_state=seed).fit(x[sample]);small_seconds=time.perf_counter()-t
    out=Path(cfg['paths']['reports'])/'results';out.mkdir(parents=True,exist_ok=True)
    frame.to_csv(out/'assignments-users.csv',index=False)
    profiles=frame.drop(columns='user_key').groupby('cluster').mean();profiles.to_csv(out/'cluster_profiles.csv')
    pd.DataFrame(scaler.inverse_transform(pca.inverse_transform(model.cluster_centers_)),columns=features).to_csv(out/'cluster_centroids.csv',index_label='cluster')
    projection=pd.DataFrame({'user_key':frame.user_key.iloc[sample].to_numpy(),'PC1':x[sample,0],
                             'PC2':x[sample,1] if x.shape[1]>1 else np.zeros(len(sample)), 'cluster':labels[sample]})
    projection.to_csv(out/'cluster_projection.csv',index=False)
    result={'created_at':utcnow(),'synthetic':cfg['synthetic'],'scope':'full warehouse descriptive rating-active users; not predictive features','users':len(frame),'features':features,'seed':seed,'candidates':scores,'selected_k':best['k'],'selection_policy':'highest sampled silhouette; inspect stability, sizes and profiles before substantive interpretation','ordinary_kmeans':{'sample_users':len(sample),'seconds':ordinary_seconds,'inertia':float(ordinary.inertia_)}}
    result['pca']={'components':int(pca.n_components_),'input_features':len(features),
                   'retained_variance':float(pca.explained_variance_ratio_.sum()),
                   'explained_variance_ratio':pca.explained_variance_ratio_.tolist(),
                   'scope':'fitted on all users for descriptive segmentation only'}
    result['ordinary_kmeans'].update(comparison='same sampled users and PCA coordinates',
        minibatch_seconds=small_seconds,minibatch_inertia=float(small.inertia_),
        label_agreement_ari=float(adjusted_rand_score(ordinary.labels_,small.labels_)))
    atomic_json(out/'clustering.json',result)
    models_path=Path(cfg['paths']['models']);models_path.mkdir(parents=True,exist_ok=True)
    with (models_path/'clustering.pkl').open('wb') as f:pickle.dump({'imputer':imputer,'scaler':scaler,'pca':pca,'model':model,'features':features},f)
    return result
