import numpy as np
import pandas as pd


def test_unknown_bias_keys_use_training_global_mean():
    from mining.baselines import fit_bias,predict_bias
    train=pd.DataFrame({'user_key':[1,1,2,2],'movie_key':[1,2,1,2],'rating':[1.,2.,4.,5.]})
    model=fit_bias(train)
    assert predict_bias(pd.DataFrame({'user_key':[999],'movie_key':[999]}),model)[0]==3.


def test_full_baseline_uses_all_events_and_only_training_means(cfg):
    from etl.load import connect
    from mining.baselines import full_baselines
    with connect(cfg) as con:
        con.execute('''CREATE TABLE FactRatings AS SELECT i%5 user_key,1 movie_key,
            (0.5+(i%10)*0.5)::DOUBLE rating,to_timestamp(1000000000+i) rating_timestamp
            FROM range(100) t(i)''')
    result=full_baselines(cfg)
    assert result['source_ratings']==100
    assert result['split_rows']=={'train':70,'validation':15,'test':15}
    assert result['training_mean']==2.75
    expected=np.array([3.,3.5,4.,4.5,5.,.5,1.,1.5,2.,2.5,3.,3.5,4.,4.5,5.])
    assert result['movie_mean']['rmse']==np.sqrt(np.mean((expected-2.75)**2))
    assert result['movie_mean']==result['global_mean']
