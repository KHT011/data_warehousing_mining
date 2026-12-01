import numpy as np
import pandas as pd


def test_pca_clustering_preserves_user_support_and_models(cfg):
    from etl.load import connect
    from mining.clustering import run
    from utils.common import checksum
    from pathlib import Path
    with connect(cfg) as con:
        con.execute("CREATE TABLE DimGenre AS SELECT 1 genre_key,'Drama' genre_name UNION ALL SELECT 2,'Comedy'")
        con.execute('CREATE TABLE BridgeMovieGenre AS SELECT 1 movie_key,1 genre_key,0.5 allocation_weight UNION ALL SELECT 1,2,0.5 UNION ALL SELECT 2,2,1.0')
        con.execute('''CREATE TABLE FactRatings AS SELECT (i%30)::BIGINT user_key,
            (i%2+1)::BIGINT movie_key, (0.5+(i%10)*0.5)::DOUBLE rating,
            to_timestamp(1000000000+i*3600) rating_timestamp FROM range(300) t(i)''')
    before=checksum(cfg['paths']['warehouse'])
    result=run(cfg)
    assignments=pd.read_csv(Path(cfg['paths']['reports'])/'results/assignments-users.csv')
    assert len(assignments)==30 and assignments.user_key.is_unique
    assert np.allclose(assignments.filter(regex='^genre_').sum(axis=1),1)
    assert result['pca']['retained_variance']>=.95
    assert sum(result['candidates'][0]['sizes'].values())==30
    assert result['ordinary_kmeans']['comparison']=='same sampled users and PCA coordinates'
    assert checksum(cfg['paths']['warehouse'])==before
    assert (Path(cfg['paths']['models'])/'clustering.pkl').exists()
