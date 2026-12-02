from pathlib import Path
import json


def test_mining_runs_in_isolation_and_records_real_artifacts(cfg):
    from etl.load import connect
    from mining.pipeline import run
    from utils.common import checksum
    with connect(cfg) as con:
        con.execute("CREATE TABLE DimMovie AS SELECT i movie_key,1990 release_year FROM range(1,8) t(i)")
        con.execute("CREATE TABLE DimGenre AS SELECT 1 genre_key,'Drama' genre_name")
        con.execute('CREATE TABLE BridgeMovieGenre AS SELECT i movie_key,1 genre_key,1.0 allocation_weight FROM range(1,8) t(i)')
        con.execute("CREATE TABLE ETLRun AS SELECT 'fixture' run_id,TIMESTAMP '2026-01-01' finished_at")
        con.execute('''CREATE TABLE FactRatings AS SELECT i::VARCHAR rating_event_id,
            (i%30)::BIGINT user_key,(i%7+1)::BIGINT movie_key,
            (0.5+(i%10)*0.5)::DOUBLE rating,to_timestamp(1000000000+i*3600) rating_timestamp
            FROM range(300) t(i)''')
    before=checksum(cfg['paths']['warehouse'])
    result=run(cfg)
    assert result['status']=='success' and result['synthetic'] is True
    assert set(result['steps'])=={'features','baselines','full_baselines','regression','clustering','scaling','report'}
    output=Path(result['output'])
    manifest=json.loads((output/'results/feature_manifest.json').read_text())
    assert manifest['source_ratings']==300
    assert not list(Path(cfg['paths']['reports']).rglob('*.md'))
    for name in ['regression.png','clustering.png','scaling.png']:
        assert (output/'figures'/name).is_file()
        assert (Path(cfg['paths']['reports'])/'results/mining-figures'/name).is_file()
    assert (output/'results/model_comparison.csv').is_file()
    assert (Path(result['processed'])/'regression/features.parquet').is_file()
    assert checksum(cfg['paths']['warehouse'])==before


def test_missing_warehouse_does_not_start_an_experiment(cfg):
    import pytest
    from mining.pipeline import run
    with pytest.raises(FileNotFoundError,match='warehouse'):
        run(cfg)
