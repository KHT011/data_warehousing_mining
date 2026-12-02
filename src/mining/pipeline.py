"""Run the retained mining experiments against a read-only warehouse."""
from copy import deepcopy
import importlib.metadata
import os
from pathlib import Path
import platform
import shutil
import time

from threadpoolctl import threadpool_limits
from utils.common import atomic_json, checksum, utcnow, writer_lock


PROTOCOL={'version':2,'inference':'exploratory revision; previous test results were examined',
    'history':'all eligible warehouse ratings, strictly earlier timestamps; heldout cutoff frozen',
    'smoothing':20,'temporal_fractions':[.55,.70,.85],
    'xgboost':{'depths':[3,6],'max_trees':600,'early_stopping':30,'learning_rate':.05,
               'min_child_weight':20,'reg_lambda':10,'subsample':.8,'colsample_bytree':.8},
    'bias_penalties':[5,10,25],'bootstrap_error_repetitions':200,
    'clustering':{'affinity_shrinkage':5,'normalization':'L2','PCA_variance':.95,
        'EM_components':[1,2,3,4,5,6,8],'KMeans_clusters':[2,3,4,5,6,8],
        'fit_users_max':20000,'assessment_users_max':5000,'EM_initializations':2,
        'EM_iterations':200,'EM_reg_covar':.0001,'bootstrap_refits':5,'seeds':[42,43]},
    'numeric_threads':2,'selection':'pooled temporal validation MSE for XGBoost; converged BIC for EM'}


def archive_published(reports,identifier):
    reports=Path(reports);source=reports/'results';target=reports/'history'/('mining-before-'+identifier)
    for name in ['MINING.md','mining.json','mining-verification.json','mining-tests.log','mining-full.log','mining-figures']:
        old=source/name
        if not old.exists():continue
        destination=target/name
        destination.parent.mkdir(parents=True,exist_ok=True)
        if old.is_dir():shutil.copytree(old,destination)
        else:shutil.copy2(old,destination)
        for original in old.rglob('*') if old.is_dir() else [old]:
            if original.is_file():
                copied=destination/original.relative_to(old) if old.is_dir() else destination
                if checksum(original)!=checksum(copied):raise ValueError('Historical evidence copy differs')
    return target


def run(cfg):
    if not Path(cfg['paths']['warehouse']).is_file():
        raise FileNotFoundError('Build the warehouse before running mining.')
    from pipeline import new_run_id
    from mining import features, baselines, regression, clustering, scaling, report
    cfg=deepcopy(cfg)
    cfg['warehouse']['memory_limit']='4GB'
    identifier=new_run_id()
    reports=Path(cfg['paths']['reports'])
    output=reports/'mining'/identifier
    processed=Path(cfg['paths']['processed'])/'mining'/identifier
    cfg['paths'].update(reports=str(output),processed=str(processed),models=str(processed/'models'))
    result={'run_id':identifier,'created_at':utcnow(),'synthetic':cfg['synthetic'],
            'status':'running','output':str(output),'processed':str(processed),'steps':{},
            'configuration':cfg,'protocol':PROTOCOL,
            'environment':{'python':platform.python_version(),'platform':platform.platform(),
                           'cpu_count':os.cpu_count(),'numeric_threads':2,
                           'versions':{p:importlib.metadata.version(p) for p in
                                       ['duckdb','numpy','pandas','scikit-learn','xgboost-cpu']}},
            'code_sha256':{p.name:checksum(p) for p in Path(__file__).parent.glob('*.py')}}
    started=time.perf_counter()
    with writer_lock(Path(cfg['paths']['state'])/'pipeline'), writer_lock(cfg['paths']['warehouse']), threadpool_limits(limits=2):
        result['warehouse_sha256_before']=checksum(cfg['paths']['warehouse'])
        atomic_json(output/'run.json',result)
        try:
            for name,operation in [('features',features.prepare),('baselines',baselines.run),
                                   ('full_baselines',baselines.full_baselines),('regression',regression.run),
                                   ('clustering',clustering.run),('scaling',scaling.run),('report',report.run)]:
                print(f'Mining: {name}',flush=True)
                step_start=time.perf_counter()
                operation(cfg)
                result['steps'][name]={'status':'success','seconds':time.perf_counter()-step_start}
                atomic_json(output/'run.json',result)
            result['warehouse_sha256_after']=checksum(cfg['paths']['warehouse'])
            if result['warehouse_sha256_before']!=result['warehouse_sha256_after']:
                raise ValueError('Warehouse changed during read-only mining')
            result.update(status='success',finished_at=utcnow(),seconds=time.perf_counter()-started)
            atomic_json(output/'run.json',result)
            # Publish small presentation artifacts; retain each complete run locally.
            published=reports/'results'
            result['previous_evidence_archive']=str(archive_published(reports,identifier))
            figure_target=published/'mining-figures'
            figure_target.mkdir(parents=True,exist_ok=True)
            for figure in (output/'figures').glob('*.png'):
                shutil.copy2(figure,figure_target/figure.name)
            text=(output/'results/MINING.md').read_text(encoding='utf-8')
            (published/'MINING.md').write_text(text.replace('../figures/','mining-figures/'),encoding='utf-8')
            atomic_json(published/'mining-verification.json',{'created_at':utcnow(),'run_id':identifier,
                'pipeline_status':'success','warehouse_sha256_unchanged':True,
                'acceptance_tests':'not run by mine; see separately recorded test evidence',
                'model_reload_checks':'pending separate acceptance check'})
            atomic_json(reports/'results/mining-smoke.json' if cfg['synthetic'] else reports/'results/mining.json',result)
            atomic_json(output/'run.json',result)
        except Exception as error:
            result.update(status='failed',failed_step=name,error_type=type(error).__name__,finished_at=utcnow())
            atomic_json(output/'run.json',result)
            raise
    return result
