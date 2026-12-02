from pathlib import Path
import pandas as pd
from mining.features import build_features
from mining.scaling import run
from utils.common import atomic_json


def test_scaling_records_prepared_rows_and_fit_throughput(cfg):
    frame=pd.DataFrame({'rating_event_id':[str(i) for i in range(100)],'user_key':[i%5 for i in range(100)],
        'movie_key':[1]*100,'rating':[.5+(i%10)*.5 for i in range(100)],'timestamp':range(100),
        'release_year':[1990]*100,'genre':['Drama']*100})
    frame,manifest=build_features(frame)
    source=Path(cfg['paths']['processed'])/'regression';source.mkdir(parents=True)
    frame.to_parquet(source/'features.parquet',index=False);atomic_json(source/'manifest.json',manifest)
    result=run(cfg,limit=100)
    assert result['results'][0]['sample_rows']==100
    assert result['results'][0]['train_rows']==70
    assert result['results'][0]['fit_seconds']>0
