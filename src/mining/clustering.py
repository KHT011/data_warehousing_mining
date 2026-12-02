"""Descriptive genre-affinity profiles: normalized PCA, EM and K-Means."""
import pickle
import time
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.cluster import MiniBatchKMeans
from sklearn.decomposition import PCA
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import normalize
from sklearn.metrics import (silhouette_score,davies_bouldin_score,
                             calinski_harabasz_score,adjusted_rand_score)
from utils.common import atomic_json,utcnow
from etl.load import connect


def internal_scores(x,labels):
    if not 1<len(np.unique(labels))<len(labels):
        return {'silhouette':None,'davies_bouldin':None,'calinski_harabasz':None}
    return {'silhouette':float(silhouette_score(x,labels)),
            'davies_bouldin':float(davies_bouldin_score(x,labels)),
            'calinski_harabasz':float(calinski_harabasz_score(x,labels))}


def stability_summary(fits):
    usable=[r['ari'] for r in fits if r['converged'] and r['ari'] is not None]
    return {'fits':fits,'valid_fits':len(usable),'failed_fits':sum(not r['converged'] for r in fits),
            'mean_ari':float(np.mean(usable)) if usable else None}


def make_model(algorithm,k,seed):
    if algorithm=='em':
        return GaussianMixture(n_components=k,covariance_type='diag',n_init=2,
                               max_iter=200,reg_covar=.0001,random_state=seed)
    return MiniBatchKMeans(n_clusters=k,batch_size=4096,n_init=3,random_state=seed)


def run(cfg):
    with connect(cfg,read_only=True) as con:
        users=con.execute('''SELECT user_key,count(*) rating_count,avg(rating) mean_rating,
            stddev_pop(rating) rating_std,date_diff('day',min(rating_timestamp),max(rating_timestamp)) activity_span_days
            FROM FactRatings GROUP BY user_key ORDER BY user_key''').fetchdf()
        con.register('user_stats',users)
        affinity=con.execute('''SELECT f.user_key,genre_name,
            sum((rating-u.mean_rating)*allocation_weight)/(sum(allocation_weight)+5.0) affinity
            FROM FactRatings f JOIN user_stats u USING(user_key)
            JOIN BridgeMovieGenre USING(movie_key) JOIN DimGenre USING(genre_key)
            GROUP BY f.user_key,genre_name''').fetchdf()
    wide=affinity.pivot(index='user_key',columns='genre_name',values='affinity').reindex(users.user_key).fillna(0)
    wide.columns=['affinity_'+g for g in wide.columns]
    raw=wide.to_numpy()
    eligible=np.linalg.norm(raw,axis=1)>1e-12
    users=users.join(wide,on='user_key');users['cluster']=-1
    out=Path(cfg['paths']['reports'])/'results';out.mkdir(parents=True,exist_ok=True)
    models=Path(cfg['paths']['models']);models.mkdir(parents=True,exist_ok=True)
    result={'created_at':utcnow(),'synthetic':cfg['synthetic'],'protocol_version':2,
        'users':len(users),'eligible_users':int(eligible.sum()),'uninformative_users':int((~eligible).sum()),
        'features':wide.columns.tolist(),'representation':'user-centered, allocation-weighted genre affinity / (genre_weight+5), L2 normalization then PCA95%',
        'scope':'all-user descriptive profiles; no ground-truth classes and no predictive use of clusters',
        'candidates':[],'selected':{},'pca':{'components':0,'retained_variance':None},
        'status':'no_informative_profiles','selected_k':None}
    state={'model':None,'pca':None,'features':wide.columns.tolist(),'normalization':'L2','zero_tolerance':1e-12}
    projection=pd.DataFrame(columns=['user_key','PC1','PC2','cluster'])
    if eligible.sum()>=3:
        normalized=normalize(raw[eligible],norm='l2')
        if np.var(normalized,axis=0).sum()>1e-12:
            pca=PCA(n_components=.95,svd_solver='full');x=pca.fit_transform(normalized)
            state['pca']=pca
            result['pca']={'components':int(pca.n_components_),'retained_variance':float(pca.explained_variance_ratio_.sum()),
                           'explained_variance_ratio':pca.explained_variance_ratio_.tolist()}
            rng=np.random.default_rng(cfg['project']['seed'])
            fit=np.sort(rng.choice(len(x),min(20000,len(x)),replace=False))
            sample=np.sort(rng.choice(len(x),min(cfg['mining']['silhouette_sample_limit'],len(x)),replace=False))
            result.update(fit_users=len(fit),assessment_users=len(sample))
            fitted={}
            for algorithm in ['em','kmeans']:
                counts=([1]+cfg['mining']['cluster_k_values']) if algorithm=='em' else cfg['mining']['cluster_k_values']
                for k in counts:
                    if k>len(fit) or k>=len(x):continue
                    started=time.perf_counter();model=make_model(algorithm,k,42)
                    model.fit(x[fit] if algorithm=='em' else x)
                    converged=bool(model.converged_) if algorithm=='em' else True
                    labels=model.predict(x)
                    alternate=make_model(algorithm,k,43).fit(x[fit] if algorithm=='em' else x)
                    alt_ok=bool(alternate.converged_) if algorithm=='em' else True
                    row={'algorithm':algorithm,'k':k,'converged':converged,'alternate_converged':alt_ok,
                         'bic':float(model.bic(x[fit])) if algorithm=='em' else None,
                         **internal_scores(x[sample],labels[sample]),
                         'seed_stability_ari':float(adjusted_rand_score(labels[sample],alternate.predict(x[sample])))
                            if converged and alt_ok and k>1 else None,
                         'sizes':np.bincount(labels,minlength=k).tolist(),'effective_clusters':int(len(np.unique(labels))),
                         'seconds':time.perf_counter()-started,
                         'iterations':int(model.n_iter_) if algorithm=='em' else int(model.n_steps_),
                         'alternate_iterations':int(alternate.n_iter_) if algorithm=='em' else int(alternate.n_steps_)}
                    result['candidates'].append(row);fitted[(algorithm,k)]=(model,labels)
                    print('Cluster candidate',row,flush=True)
            for algorithm in ['em','kmeans']:
                choices=[r for r in result['candidates'] if r['algorithm']==algorithm and r['converged']]
                if algorithm=='kmeans':choices=[r for r in choices if r['silhouette'] is not None and r['effective_clusters']==r['k']]
                if not choices:
                    result['selected'][algorithm]={'status':'no converged nondegenerate candidate'}
                    continue
                best=min(choices,key=lambda r:r['bic']) if algorithm=='em' else max(choices,key=lambda r:r['silhouette'])
                model,labels=fitted[(algorithm,best['k'])]
                checks=[]
                for repetition in range(5):
                    indices=rng.choice(fit,len(fit),replace=True)
                    boot=make_model(algorithm,best['k'],42+repetition).fit(x[indices])
                    ok=bool(boot.converged_) if algorithm=='em' else True
                    checks.append({'converged':ok,'seed':42+repetition,
                        'ari':float(adjusted_rand_score(labels[sample],boot.predict(x[sample]))) if ok and best['k']>1 else None,
                        'iterations':int(boot.n_iter_) if algorithm=='em' else int(boot.n_steps_)})
                selected={**best,'bootstrap':stability_summary(checks),
                          'selection':'lowest converged BIC' if algorithm=='em' else 'highest sampled silhouette'}
                if algorithm=='em':
                    selected['mean_max_membership']=float(model.predict_proba(x[sample]).max(axis=1).mean())
                    users.loc[eligible,'cluster']=labels
                    result.update(status='single_component' if best['k']==1 else 'segmented',selected_k=best['k'])
                    state['model']=model
                    projection=pd.DataFrame({'user_key':users.loc[eligible,'user_key'].iloc[sample].to_numpy(),
                        'PC1':x[sample,0],'PC2':x[sample,1] if x.shape[1]>1 else np.zeros(len(sample)),
                        'cluster':labels[sample]})
                    memberships=model.predict_proba(x)
                    soft=pd.DataFrame(memberships,columns=[f'component_{i}' for i in range(best['k'])])
                    soft.insert(0,'user_key',users.loc[eligible,'user_key'].to_numpy())
                    soft.to_parquet(out/'memberships-users.parquet',index=False)
                else:
                    reference=users[['user_key']].copy();reference['cluster']=-1
                    reference.loc[eligible,'cluster']=labels
                    reference.to_csv(out/'assignments-kmeans.csv',index=False)
                result['selected'][algorithm]=selected
            if state['model'] is None:result['status']='no_converged_em'
        else:result['status']='no_profile_variation'
    elif eligible.sum():result['status']='insufficient_informative_profiles'
    result['unassigned_users']=int(users.cluster.eq(-1).sum())
    users.to_csv(out/'assignments-users.csv',index=False)
    users.drop(columns='user_key').groupby('cluster').mean().to_csv(out/'cluster_profiles.csv')
    projection.to_csv(out/'cluster_projection.csv',index=False)
    with (models/'clustering.pkl').open('wb') as handle:pickle.dump(state,handle)
    result['limitations']='Internal validity is not external accuracy; ARI measures agreement, not ground truth. Five bootstrap fits are exploratory. PCA fits all informative users for descriptive use only.'
    atomic_json(out/'clustering.json',result)
    return result
