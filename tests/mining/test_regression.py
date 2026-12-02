import json
from pathlib import Path
import pandas as pd
from utils.common import atomic_json
from mining.features import prepare
from mining.regression import run


def test_model_parameters_and_metrics_are_strict_json(cfg):
    frame=pd.DataFrame({'rating_event_id':[str(i) for i in range(100)],'user_key':[i%5 for i in range(100)],'movie_key':[i%7 for i in range(100)],'rating':[.5+(i%10)/2 for i in range(100)],'timestamp':list(range(100)),'release_year':[1990]*100,'genre':['Drama']*100})
    from etl.load import connect
    from mining.baselines import run as baselines
    with connect(cfg) as con:
        con.register('raw',frame)
        con.execute('CREATE TABLE FactRatings AS SELECT rating_event_id,user_key,movie_key,rating,to_timestamp(timestamp) rating_timestamp FROM raw')
        con.execute('CREATE TABLE DimMovie AS SELECT i movie_key,1990 release_year FROM range(7) t(i)')
        con.execute("CREATE TABLE DimGenre AS SELECT 1 genre_key,'Drama' genre_name")
        con.execute('CREATE TABLE BridgeMovieGenre AS SELECT i movie_key,1 genre_key FROM range(7) t(i)')
        con.execute("CREATE TABLE ETLRun AS SELECT 'test' run_id,TIMESTAMP '2026-01-01' finished_at")
    prepare(cfg,limit=100);baselines(cfg)
    result=run(cfg)
    encoded=(Path(cfg['paths']['reports'])/'results'/'regression.json').read_text()
    def reject_non_json_number(value):raise ValueError(value)
    assert json.loads(encoded,parse_constant=reject_non_json_number)['test_unclipped']['n']==15
    assert result['test_unclipped']['rmse']>=0
    assert len(result['budget'])==4
    assert {r['fold'] for r in result['budget']}=={'fold-1','fold-2'}
