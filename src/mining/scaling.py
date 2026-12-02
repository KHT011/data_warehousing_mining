"""Controlled fit throughput on nested, already prepared feature samples."""
import time
from pathlib import Path
import pandas as pd
import numpy as np
from sklearn.impute import SimpleImputer
from xgboost import XGBRegressor
from utils.common import atomic_json,read_json,utcnow


def run(cfg,limit=None):
    source=Path(cfg['paths']['processed'])/'regression'
    frame=pd.read_parquet(source/'features.parquet')
    manifest=read_json(source/'manifest.json')
    maximum=min(int(limit or cfg['mining']['regression_sample_limit']),len(frame))
    sizes=sorted(set(min(maximum,n) for n in [100000,500000,1000000]))
    order=np.random.default_rng(cfg['project']['seed']).permutation(len(frame))
    results=[]
    for size in sizes:
        started=time.perf_counter();subset=frame.iloc[order[:size]]
        train=subset[subset.split=='train'];imputer=SimpleImputer(strategy='median',keep_empty_features=True)
        x=imputer.fit_transform(train[manifest['features']]);preparation=time.perf_counter()-started
        model=XGBRegressor(n_estimators=100,max_depth=4,min_child_weight=20,reg_lambda=10,
            learning_rate=.05,tree_method='hist',n_jobs=2,random_state=cfg['project']['seed'])
        started=time.perf_counter();model.fit(x,train.rating);seconds=time.perf_counter()-started
        results.append({'sample_rows':size,'train_rows':len(train),'preparation_seconds':preparation,
                        'fit_seconds':seconds,'training_rows_per_second':len(train)/seconds})
    out=Path(cfg['paths']['reports'])/'results'
    record={'created_at':utcnow(),'synthetic':cfg['synthetic'],'settings':{'n_estimators':100,'max_depth':4,'threads':2},
        'scope':'Nested deterministic subsamples of the prepared 1M cohort, fixed original split boundaries. Preparation is subset selection and imputation; full warehouse feature preparation is measured once in the features stage. Single local observations, not distributed scaling.',
        'results':results}
    atomic_json(out/'scaling.json',record)
    pd.DataFrame(results).to_csv(out/'scaling.csv',index=False)
    return record
