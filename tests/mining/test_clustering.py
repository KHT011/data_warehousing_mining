import numpy as np
import pandas as pd


def test_pca_clustering_preserves_user_support_and_models(cfg,monkeypatch):
    from etl.load import connect
    from mining.clustering import run
    from utils.common import checksum
    from pathlib import Path
    with connect(cfg) as con:
        con.execute("CREATE TABLE DimGenre AS SELECT 1 genre_key,'Drama' genre_name UNION ALL SELECT 2,'Comedy'")
        con.execute('CREATE TABLE BridgeMovieGenre AS SELECT i movie_key,(i%2+1) genre_key,1.0 allocation_weight FROM range(1,7) t(i)')
        con.execute('''CREATE TABLE FactRatings AS SELECT floor(i/30)::BIGINT user_key,
            (i%6+1)::BIGINT movie_key,(0.5+((i*7+floor(i/30)*3)%10)*0.5)::DOUBLE rating,
            to_timestamp(1000000000+i*3600) rating_timestamp FROM range(900) t(i)''')
    before=checksum(cfg['paths']['warehouse'])
    cfg['mining']['cluster_k_values']=[2]
    result=run(cfg)
    assignments=pd.read_csv(Path(cfg['paths']['reports'])/'results/assignments-users.csv')
    assert len(assignments)==30 and assignments.user_key.is_unique
    assert result['eligible_users']+result['uninformative_users']==30
    assert result['pca']['retained_variance']>=.95
    assert sum(result['candidates'][0]['sizes'])==30
    assert result['selected']['em']['converged'] is True
    assert result['selected']['em']['alternate_iterations']>=1
    assert len(result['selected']['em']['bootstrap']['fits'])==5
    assert checksum(cfg['paths']['warehouse'])==before
    assert (Path(cfg['paths']['models'])/'clustering.pkl').exists()
    cfg['mining']['cluster_k_values']=[]
    single=run(cfg)
    assert single['selected_k']==1 and single['status']=='single_component'
    assert single['selected']['em']['seed_stability_ari'] is None
    assert single['selected']['em']['bootstrap']['mean_ari'] is None
    from mining import clustering
    original=clustering.make_model
    def one_iteration(algorithm,k,seed):
        model=original(algorithm,k,seed)
        if algorithm=='em':model.max_iter=1
        return model
    monkeypatch.setattr(clustering,'make_model',one_iteration)
    cfg['mining']['cluster_k_values']=[2]
    failed=run(cfg)
    assert failed['status']=='no_converged_em'
    assert failed['unassigned_users']==30
    assert all(not row['converged'] and row['seed_stability_ari'] is None
               for row in failed['candidates'] if row['algorithm']=='em')
