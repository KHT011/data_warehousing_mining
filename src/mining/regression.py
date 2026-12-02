"""XGBoost with expanding-window validation and full-history reference models."""
import pickle
import time
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from xgboost import XGBRegressor
from utils.common import read_json,atomic_json,utcnow
from mining.evaluation import metrics,paired_user_bootstrap


def run(cfg):
    source=Path(cfg['paths']['processed'])/'regression'
    manifest=read_json(source/'manifest.json');features=manifest['features']
    budgets=[];finalists={};started=time.perf_counter()
    for fold in manifest['folds']:
        frame=pd.read_parquet(source/fold['file'])
        training=frame.timestamp<fold['train_end']
        validating=(frame.timestamp>=fold['train_end'])&(frame.timestamp<fold['validation_end'])
        train=frame.loc[training];val=frame.loc[validating]
        imputer=SimpleImputer(strategy='median',add_indicator=True,keep_empty_features=True)
        x=imputer.fit_transform(train[features]);v=imputer.transform(val[features])
        for depth in [3,6]:
            t=time.perf_counter()
            model=XGBRegressor(n_estimators=600,max_depth=depth,learning_rate=.05,
                min_child_weight=20,reg_lambda=10,subsample=.8,colsample_bytree=.8,
                objective='reg:squarederror',tree_method='hist',n_jobs=2,
                random_state=cfg['project']['seed'],early_stopping_rounds=30)
            model.fit(x,train.rating,eval_set=[(x,train.rating),(v,val.rating)],verbose=False)
            score=metrics(val.rating,model.predict(v))
            row={'fold':fold['name'],'max_depth':depth,'validation':score,
                 'best_trees':int(model.best_iteration+1),'seconds':time.perf_counter()-t,
                 'train_end':fold['train_end'],'validation_end':fold['validation_end']}
            budgets.append(row);print('Validation candidate',row,flush=True)
            if fold['name']=='fold-2':finalists[depth]=(model,imputer)
        del x,v,train,val,frame
    pooled={depth:sum(r['validation']['rmse']**2*r['validation']['n'] for r in budgets if r['max_depth']==depth)/
            sum(r['validation']['n'] for r in budgets if r['max_depth']==depth) for depth in [3,6]}
    depth=min(pooled,key=pooled.get);model,imputer=finalists[depth]
    frame=pd.read_parquet(source/'features.parquet');test=frame[frame.split=='test']
    pred=model.predict(imputer.transform(test[features]));clipped=np.clip(pred,.5,5)
    out=Path(cfg['paths']['reports'])/'results'
    baseline=pd.read_csv(out/'predictions-baselines.csv',dtype={'rating_event_id':str})
    if baseline.rating_event_id.tolist()!=test.rating_event_id.tolist():
        raise ValueError('Baseline and XGBoost test cohorts differ')
    baseline_record=read_json(out/'baselines.json')
    with (Path(cfg['paths']['models'])/'bias.pkl').open('rb') as handle:bias=pickle.load(handle)
    warm=test.user_key.isin(bias['users'])&test.movie_key.isin(bias['movies'])
    predictions={'global_mean':baseline.mean_prediction.to_numpy(),
                 'movie_mean':baseline.movie_prediction.to_numpy(),
                 'bias':np.clip(baseline.bias_prediction.to_numpy(),.5,5),'xgboost':clipped}
    comparisons={name:{'overall':metrics(test.rating,p),'warm':metrics(test.loc[warm,'rating'],p[warm]),
                      'cold':metrics(test.loc[~warm,'rating'],p[~warm])} for name,p in predictions.items()}
    parameters=model.get_params();parameters.pop('missing',None)
    result={'created_at':utcnow(),'synthetic':cfg['synthetic'],'protocol_version':2,
        'inference_status':'exploratory revision: prior test scores were examined',
        'sample_rows':len(frame),'train_rows':manifest['splits']['train']['rows'],'test_rows':len(test),
        'training_seconds':time.perf_counter()-started,'budget':budgets,
        'pooled_validation_mse':pooled,'selection_policy':'minimum pooled validation MSE; retain second-fold model',
        'selected_parameters':parameters,'best_trees':int(model.best_iteration+1),'features':features,
        'test_unclipped':metrics(test.rating,pred),'test_clipped':metrics(test.rating,clipped),
        'warm_start':metrics(test.loc[warm,'rating'],clipped[warm]),
        'cold_start':metrics(test.loc[~warm,'rating'],clipped[~warm]),'comparisons':comparisons,
        'uncertainty':{name:paired_user_bootstrap(test,reference,clipped,cfg['project']['seed'])
                       for name,reference in predictions.items() if name!='xgboost'},
        'uncertainty_direction':'clipped MSE(reference)-MSE(XGBoost); positive favors XGBoost',
        'uncertainty_by_cohort':{cohort:{name:paired_user_bootstrap(test.loc[mask],reference[mask],clipped[mask],cfg['project']['seed'])
            for name,reference in predictions.items() if name!='xgboost'} if mask.any() else None
            for cohort,mask in [('warm',warm),('cold',~warm)]},
        'learning_curves':model.evals_result(),'training_history_events':baseline_record['training_history_events'],
        'comparison_limit':baseline_record['comparison_limit']}
    models=Path(cfg['paths']['models']);model.save_model(models/'xgboost.json')
    with (models/'imputer.pkl').open('wb') as handle:pickle.dump(imputer,handle)
    atomic_json(out/'regression.json',result)
    saved=test[['rating_event_id','user_key','movie_key','rating']].copy()
    saved['prediction']=pred;saved['clipped_prediction']=clipped
    saved.to_csv(out/'predictions-xgboost.csv',index=False)
    pd.DataFrame({'feature':imputer.get_feature_names_out(features),'importance':model.feature_importances_}).sort_values('importance',ascending=False).to_csv(out/'feature_importance.csv',index=False)
    return result
