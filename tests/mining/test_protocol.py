from pathlib import Path
import numpy as np
import pandas as pd


def test_full_histories_respect_both_cutoffs_and_timestamp_peers(cfg):
    from etl.load import connect
    from mining.features import history_features
    with connect(cfg) as con:
        con.execute('''CREATE TABLE FactRatings AS SELECT * FROM (VALUES
            ('a',1,1,1.,to_timestamp(1)),('b',1,1,5.,to_timestamp(2)),
            ('peer',1,1,3.,to_timestamp(2)),('c',1,1,4.,to_timestamp(3)),
            ('v',1,1,.5,to_timestamp(5)),('t',1,1,5.,to_timestamp(6)))
            t(rating_event_id,user_key,movie_key,rating,rating_timestamp)''')
    frame=pd.DataFrame({'rating_event_id':['a','b','c','v','t'],'user_key':[1]*5,
                        'movie_key':[1]*5,'timestamp':[1,2,3,5,6]})
    for cutoff,expected,counts in [(3,[3.,1.,3.,3.,3.],[0,1,3,3,3]),
                                   (5,[3.,1.,3.,3.25,3.25],[0,1,3,4,4])]:
        actual,n=history_features(cfg,frame,cutoff)
        np.testing.assert_allclose(actual.user_mean,expected)
        np.testing.assert_array_equal(actual.user_count,counts)
        assert n==(3 if cutoff==3 else 4)
        with connect(cfg) as con:
            con.execute("UPDATE FactRatings SET rating=2 WHERE rating_event_id IN ('v','t')")
        changed,_=history_features(cfg,frame,cutoff)
        pd.testing.assert_frame_equal(actual,changed)
    with connect(cfg) as con:con.execute("UPDATE FactRatings SET rating=.5 WHERE rating_event_id='c'")
    changed,_=history_features(cfg,frame,5)
    np.testing.assert_allclose(changed.loc[:2,'user_mean'],[3.,1.,3.])


def test_fast_bias_equals_original_estimator_and_handles_unknown_keys():
    from mining.baselines import fit_bias,fit_bias_fast,predict_bias
    train=pd.DataFrame({'user_key':[10,10,20,20],'movie_key':[100,200,100,200],'rating':[1.,2.,4.,5.]})
    expected=fit_bias(train,10.)
    actual=fit_bias_fast(train,10.)
    np.testing.assert_allclose(predict_bias(train,actual),predict_bias(train,expected))
    assert predict_bias(pd.DataFrame({'user_key':[999],'movie_key':[999]}),actual)[0]==3.


def test_em_stability_excludes_failed_fits_and_single_component_agreement():
    from mining.clustering import stability_summary,internal_scores
    result=stability_summary([{'converged':True,'ari':.8},{'converged':False,'ari':.99},
                              {'converged':True,'ari':.6}])
    assert result['valid_fits']==2 and result['failed_fits']==1
    assert result['mean_ari']==.7
    assert stability_summary([{'converged':False,'ari':None}])['mean_ari'] is None
    assert internal_scores(np.ones((6,2)),np.zeros(6,dtype=int))['silhouette'] is None


def test_zero_affinity_users_are_not_invented_clusters(cfg):
    from etl.load import connect
    from mining.clustering import run
    with connect(cfg) as con:
        con.execute("CREATE TABLE DimGenre AS SELECT 1 genre_key,'Drama' genre_name")
        con.execute('CREATE TABLE BridgeMovieGenre AS SELECT 1 movie_key,1 genre_key,1.0 allocation_weight')
        con.execute('''CREATE TABLE FactRatings AS SELECT i%10 user_key,1 movie_key,3.0 rating,
            to_timestamp(1000000000+i) rating_timestamp FROM range(100) t(i)''')
    result=run(cfg)
    assert result['users']==10 and result['eligible_users']==0
    assert result['status']=='no_informative_profiles'
    users=pd.read_csv(Path(cfg['paths']['reports'])/'results/assignments-users.csv')
    assert len(users)==10 and users.cluster.eq(-1).all()


def test_published_evidence_archived_before_replacement(tmp_path):
    from mining.pipeline import archive_published
    root=tmp_path/'reports'; old=root/'results'
    (old/'mining-figures').mkdir(parents=True)
    (old/'MINING.md').write_text('previous report')
    (old/'mining-verification.json').write_text('{"previous":true}')
    (old/'mining-figures/clustering.png').write_bytes(b'old plot')
    saved=archive_published(root,'new-run')
    assert not (saved/'MINING.md').exists()
    assert (saved/'mining-figures/clustering.png').read_bytes()==b'old plot'
    assert (old/'MINING.md').read_text()=='previous report'
