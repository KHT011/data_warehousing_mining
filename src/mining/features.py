import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
from utils.common import atomic_json, utcnow


def history_features(cfg, frame, cutoff):
    """Full warehouse history: timestamp peers and heldout labels never contribute."""
    from etl.load import connect
    out=frame.copy()
    training=out.timestamp<cutoff
    with connect(cfg,read_only=True) as con:
        con.register('selected',out[['rating_event_id','timestamp']])
        con.execute('''CREATE TEMP TABLE history AS SELECT rating_event_id,user_key,movie_key,rating,
            epoch(rating_timestamp)::BIGINT AS timestamp FROM FactRatings WHERE epoch(rating_timestamp) < ?''',[cutoff])
        count,mean=con.execute('SELECT count(*),avg(rating) FROM history').fetchone()
        if not count:raise ValueError('Empty historical training period')
        clock=con.execute('''WITH clock AS (SELECT timestamp,sum(rating) total,count(*) n FROM history GROUP BY timestamp),
            prior AS (SELECT timestamp,sum(total) OVER w/nullif(sum(n) OVER w,0) mean FROM clock
            WINDOW w AS (ORDER BY timestamp ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING))
            SELECT rating_event_id,mean FROM selected JOIN prior USING(timestamp)''').fetchdf().set_index('rating_event_id')
        fallback=pd.Series(mean,index=out.index,dtype=float)
        fallback.loc[training]=out.loc[training,'rating_event_id'].map(clock['mean']).fillna(3.).to_numpy()
        out['historical_global_mean']=fallback
        for key,prefix in [('user_key','user'),('movie_key','movie')]:
            aggregates=con.execute(f'SELECT {key},sum(rating) total,count(*) n FROM history GROUP BY {key}').fetchdf().set_index(key)
            earlier=con.execute(f'''WITH earlier AS (SELECT rating_event_id,count(*) OVER w n,sum(rating) OVER w total
                FROM history WINDOW w AS (PARTITION BY {key} ORDER BY timestamp RANGE BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING))
                SELECT e.* FROM earlier e JOIN selected s USING(rating_event_id)''').fetchdf().set_index('rating_event_id')
            if not out.loc[training,'rating_event_id'].isin(earlier.index).all():
                raise ValueError('Selected training event missing from warehouse history')
            counts=out[key].map(aggregates.n).fillna(0).astype(float)
            sums=out[key].map(aggregates.total).fillna(0)
            counts.loc[training]=out.loc[training,'rating_event_id'].map(earlier.n).to_numpy()
            sums.loc[training]=out.loc[training,'rating_event_id'].map(earlier.total).fillna(0).to_numpy()
            out[prefix+'_count']=counts
            out[prefix+'_mean']=(sums/counts.replace(0,np.nan)).fillna(fallback)
            out[prefix+'_smoothed']=(sums+20*fallback)/(counts+20)
            out[prefix+'_log_count']=np.log1p(counts)
    return out,count


def build_features(df, train_fraction=.70, validation_fraction=.15):
    df=df.sort_values(['timestamp','rating_event_id']).reset_index(drop=True).copy()
    if len(df)<10:
        raise ValueError('At least ten events needed for chronological evaluation')
    train_end=int(df.iloc[min(int(len(df)*train_fraction),len(df)-1)].timestamp)
    validation_end=int(df.iloc[min(int(len(df)*(train_fraction+validation_fraction)),len(df)-1)].timestamp)
    df['split']=np.where(df.timestamp<train_end,'train',np.where(df.timestamp<validation_end,'validation','test'))
    train=df[df.split=='train']
    if any((df.split==s).sum()==0 for s in ['train','validation','test']):
        raise ValueError('Timestamp ties leave an empty split')
    global_mean=float(train.rating.mean())
    # Timestamp groups are atomic: simultaneous ratings cannot inform each other.
    clock=train.groupby('timestamp').rating.agg(['sum','count']).sort_index()
    history=clock.cumsum()-clock
    prior=(history['sum']/history['count'].replace(0,np.nan)).fillna(3.)
    training=df.split=='train'
    fallback=df.timestamp.map(prior).where(training,global_mean)
    for key,prefix in [('user_key','user'),('movie_key','movie')]:
        ag=train.groupby(key).rating.agg(['sum','count'])
        count=df[key].map(ag['count']).fillna(0).astype(float)
        sums=df[key].map(ag['sum']).fillna(0)
        grouped=train.groupby([key,'timestamp']).rating.agg(['sum','count']).sort_index()
        earlier=grouped.groupby(level=0).cumsum()-grouped
        index=pd.MultiIndex.from_frame(df.loc[training,[key,'timestamp']])
        sums.loc[training]=earlier['sum'].reindex(index).to_numpy()
        count.loc[training]=earlier['count'].reindex(index).to_numpy()
        df[prefix+'_mean']=np.where(count>0,sums/count.replace(0,np.nan),fallback)
        df[prefix+'_count']=count
    dates=pd.to_datetime(df.timestamp,unit='s',utc=True)
    df['rating_year']=dates.dt.year; df['rating_month']=dates.dt.month; df['rating_weekday']=dates.dt.dayofweek
    df['movie_age']=df.rating_year-df.release_year
    # DuckDB nullable integers produce pd.NA comparisons. Unknown age remains
    # missing for train-only imputation and has its separate missing-year flag.
    df['negative_movie_age']=(df.movie_age<0).fillna(False).astype(int)
    df['release_year_missing']=df.release_year.isna().astype(int)
    # Multi-hot MovieLens genres are catalog descriptors, never contemporary TMDB engagement.
    genres=sorted({g for value in train.genre.fillna('Unknown') for g in value.split('|')})
    for genre in genres:
        df['genre_'+genre]=df.genre.fillna('Unknown').map(lambda v:int(genre in v.split('|')))
    features=['user_mean','movie_mean','user_count','movie_count','rating_year','rating_month','rating_weekday','release_year','movie_age','negative_movie_age','release_year_missing']+['genre_'+g for g in genres]
    manifest={'train_end':train_end,'validation_end':validation_end,'train_global_mean':global_mean,'features':features,'training_aggregate_policy':'strictly earlier training timestamps; fixed 3.0 prior before any history','heldout_policy':'frozen training aggregates only; unseen keys use training global mean','excluded':['user_key as continuous feature','movie_key as continuous feature','popularity','vote_average','vote_count','tags'],'splits':{s:{'rows':int((df.split==s).sum()),'min_timestamp':int(df.loc[df.split==s,'timestamp'].min()),'max_timestamp':int(df.loc[df.split==s,'timestamp'].max())} for s in ['train','validation','test']}}
    return df,manifest


def prepare(cfg, limit=None):
    from etl.load import connect
    limit=int(limit or cfg['mining']['regression_sample_limit'])
    if limit<10: raise ValueError('sample limit must be >=10')
    seed=int(cfg['project']['seed'])
    with connect(cfg,read_only=True) as con:
        total=con.execute('SELECT count(*) FROM FactRatings').fetchone()[0]
        # Deterministic hash sample chosen before splitting; ORDER BY hash top-N uses bounded heap.
        frame=con.execute('''WITH chosen AS (SELECT * FROM FactRatings ORDER BY hash(rating_event_id || ?) LIMIT ?),
          catalog AS (SELECT movie_key,string_agg(genre_name,'|' ORDER BY genre_name) genre FROM BridgeMovieGenre JOIN DimGenre USING(genre_key) GROUP BY movie_key)
          SELECT f.rating_event_id,f.user_key,f.movie_key,f.rating,epoch(f.rating_timestamp)::BIGINT AS timestamp,m.release_year,c.genre
          FROM chosen f JOIN DimMovie m USING(movie_key) JOIN catalog c USING(movie_key)''',[str(seed),limit]).fetchdf()
        runs=con.execute('SELECT run_id FROM ETLRun ORDER BY finished_at').fetchall()
    frame,manifest=build_features(frame,cfg['mining']['train_fraction'],cfg['mining']['validation_fraction'])
    manifest.update(created_at=utcnow(),synthetic=cfg['synthetic'],seed=seed,source_ratings=total,sample_rows=len(frame),sample_policy='lowest deterministic DuckDB hash(event_id || seed), before split',source_run_ids=[r[0] for r in runs],code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    dest=Path(cfg['paths']['processed'])/'regression';dest.mkdir(parents=True,exist_ok=True)
    inner_end=int(frame.iloc[int(len(frame)*.55)].timestamp)
    folds=[]
    for number,cutoff,end in [(1,inner_end,manifest['train_end']),(2,manifest['train_end'],manifest['validation_end'])]:
        if not (frame.timestamp<cutoff).any() or not ((frame.timestamp>=cutoff)&(frame.timestamp<end)).any():
            raise ValueError('Timestamp ties leave an empty temporal validation fold')
        print(f'Preparing full-history fold {number}',flush=True)
        enriched,n=history_features(cfg,frame,cutoff)
        filename='fold-1.parquet' if number==1 else 'features.parquet'
        enriched.to_parquet(dest/filename,index=False)
        if number==2:
            manifest['sample_train_mean']=manifest['train_global_mean']
            manifest['train_global_mean']=float(enriched.loc[enriched.split=='test','historical_global_mean'].iloc[0])
        folds.append({'name':f'fold-{number}','train_end':cutoff,'validation_end':end,'file':filename,
                      'history_events':n,'train_rows':int((frame.timestamp<cutoff).sum()),
                      'validation_rows':int(((frame.timestamp>=cutoff)&(frame.timestamp<end)).sum())})
        del enriched
    manifest['features']+=['historical_global_mean','user_smoothed','movie_smoothed','user_log_count','movie_log_count']
    manifest.update(protocol_version=2,folds=folds,training_aggregate_policy='All warehouse events strictly earlier than each training timestamp',
                    heldout_policy='All warehouse training history frozen at the fold cutoff',
                    inference_status='exploratory revision; prior test results were examined')
    atomic_json(dest/'manifest.json',manifest)
    atomic_json(Path(cfg['paths']['reports'])/'results'/'feature_manifest.json',manifest)
    return manifest
