import json
import pickle
import time
from pathlib import Path
import numpy as np
import pandas as pd
from utils.common import atomic_json, read_json, utcnow
from mining.evaluation import metrics


def full_baselines(cfg):
    """Reproduce the progress-report baselines on all events without pandas."""
    from etl.load import connect
    started=time.perf_counter()
    with connect(cfg,read_only=True) as con:
        total=con.execute('SELECT count(*) FROM FactRatings').fetchone()[0]
        boundaries=[con.execute(f'SELECT epoch(rating_timestamp)::BIGINT FROM FactRatings ORDER BY rating_timestamp LIMIT 1 OFFSET {int(total*f)}').fetchone()[0] for f in [.7,.85]]
        con.execute('''CREATE TEMP TABLE training AS SELECT user_key,movie_key,rating FROM FactRatings
                       WHERE epoch(rating_timestamp) < ?''',[boundaries[0]])
        mean=con.execute('SELECT avg(rating) FROM training').fetchone()[0]
        con.execute('CREATE TEMP TABLE movie_means AS SELECT movie_key,avg(rating) prediction FROM training GROUP BY movie_key')
        row=con.execute('''SELECT count(*),sqrt(avg(pow(f.rating-?,2))),avg(abs(f.rating-?)),
            sqrt(avg(pow(f.rating-coalesce(m.prediction,?),2))),avg(abs(f.rating-coalesce(m.prediction,?)))
            FROM FactRatings f LEFT JOIN movie_means m USING(movie_key)
            WHERE epoch(f.rating_timestamp)>=?''',[mean,mean,mean,mean,boundaries[1]]).fetchone()
        counts=con.execute('''SELECT count(*) FILTER(WHERE epoch(rating_timestamp)<?),
            count(*) FILTER(WHERE epoch(rating_timestamp)>=? AND epoch(rating_timestamp)<?),
            count(*) FILTER(WHERE epoch(rating_timestamp)>=?) FROM FactRatings''',
            [boundaries[0],boundaries[0],boundaries[1],boundaries[1]]).fetchone()
    result={'created_at':utcnow(),'synthetic':cfg['synthetic'],'source_ratings':total,
            'split_rows':dict(zip(['train','validation','test'],counts)),
            'train_end':boundaries[0],'validation_end':boundaries[1],'training_mean':mean,
            'global_mean':dict(zip(['n','rmse','mae'],[row[0],row[1],row[2]])),
            'movie_mean':dict(zip(['n','rmse','mae'],[row[0],row[3],row[4]])),
            'seconds':time.perf_counter()-started,
            'scope':'all warehouse events; separate evaluation from sampled XGBoost; ties kept together'}
    atomic_json(Path(cfg['paths']['reports'])/'results/full-baselines.json',result)
    return result


def fit_bias(train, regularization=10., iterations=10):
    mean=float(train.rating.mean()); users={}; movies={}
    for _ in range(iterations):
        residual=train.rating-mean-train.movie_key.map(movies).fillna(0)
        g=residual.groupby(train.user_key)
        users=(g.sum()/(g.count()+regularization)).to_dict()
        residual=train.rating-mean-train.user_key.map(users).fillna(0)
        g=residual.groupby(train.movie_key)
        movies=(g.sum()/(g.count()+regularization)).to_dict()
    return {'mean':mean,'users':users,'movies':movies,'regularization':regularization,'iterations':iterations}


def predict_bias(frame, model):
    return model['mean']+frame.user_key.map(model['users']).fillna(0).to_numpy()+frame.movie_key.map(model['movies']).fillna(0).to_numpy()


def fit_bias_fast(train, regularization=10., iterations=10):
    """Same estimator as fit_bias; vector sums keep full-history fitting bounded."""
    user_keys,users=np.unique(train.user_key.to_numpy(),return_inverse=True)
    movie_keys,movies=np.unique(train.movie_key.to_numpy(),return_inverse=True)
    ratings=train.rating.to_numpy(dtype=float);mean=float(ratings.mean())
    nu=np.bincount(users);nm=np.bincount(movies)
    ub=np.zeros(len(user_keys));mb=np.zeros(len(movie_keys))
    for _ in range(iterations):
        ub=np.bincount(users,weights=ratings-mean-mb[movies])/(nu+regularization)
        mb=np.bincount(movies,weights=ratings-mean-ub[users])/(nm+regularization)
    return {'mean':mean,'users':dict(zip(user_keys,ub)),'movies':dict(zip(movie_keys,mb)),
            'regularization':regularization,'iterations':iterations}


def run(cfg):
    source=Path(cfg['paths']['processed'])/'regression'
    frame=pd.read_parquet(source/'features.parquet'); manifest=read_json(source/'manifest.json')
    from etl.load import connect
    validation=frame[frame.split=='validation']; test=frame[frame.split=='test']
    with connect(cfg,read_only=True) as con:
        train=con.execute('''SELECT user_key::INTEGER user_key,movie_key::INTEGER movie_key,rating::FLOAT rating
            FROM FactRatings WHERE epoch(rating_timestamp) < ?''',[manifest['train_end']]).fetchdf()
    started=time.perf_counter()
    # Tune the small, explicit regularization budget on validation only.
    candidates=[]; budget=[]
    for penalty in [5.,10.,25.]:
        model=fit_bias_fast(train,penalty)
        score=metrics(validation.rating,predict_bias(validation,model))
        candidates.append((score['rmse'],model)); budget.append({'regularization':penalty,'validation':score})
    model=min(candidates,key=lambda r:r[0])[1]
    mean=np.full(len(test),model['mean']); bias=predict_bias(test,model)
    movie=test.movie_key.map(train.groupby('movie_key').rating.mean()).fillna(model['mean']).to_numpy()
    warm=test.user_key.isin(train.user_key)&test.movie_key.isin(train.movie_key)
    result={'created_at':utcnow(),'synthetic':cfg['synthetic'],'manifest':manifest,'training_seconds':time.perf_counter()-started,'regularization_budget':[5,10,25],'selected_regularization':model['regularization'],'global_mean':metrics(test.rating,mean),'bias_unclipped':metrics(test.rating,bias),'bias_clipped':metrics(test.rating,np.clip(bias,.5,5)),'warm_start':metrics(test.loc[warm,'rating'],bias[warm]),'cold_start':metrics(test.loc[~warm,'rating'],bias[~warm])}
    result.update(movie_mean=metrics(test.rating,movie),validation_budget=budget)
    result.update(training_history_events=len(train),fit_sample_events=manifest['splits']['train']['rows'],
                  comparison_limit='Bias fits all historical labels; XGBoost fits sampled examples enriched with full historical statistics.')
    dest=Path(cfg['paths']['reports'])/'results';dest.mkdir(parents=True,exist_ok=True)
    atomic_json(dest/'baselines.json',result)
    frame=test[['rating_event_id','user_key','movie_key','rating']].copy();frame['mean_prediction']=mean;frame['movie_prediction']=movie;frame['bias_prediction']=bias
    frame.to_csv(dest/'predictions-baselines.csv',index=False)
    models=Path(cfg['paths']['models']);models.mkdir(parents=True,exist_ok=True)
    with (models/'bias.pkl').open('wb') as f:pickle.dump(model,f)
    return result
