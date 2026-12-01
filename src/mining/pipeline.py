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


def run(cfg):
    if not Path(cfg['paths']['warehouse']).is_file():
        raise FileNotFoundError('Build the warehouse before running mining.')
    from pipeline import new_run_id
    from mining import features, baselines, regression, clustering, scaling, report
    cfg=deepcopy(cfg)
    identifier=new_run_id()
    reports=Path(cfg['paths']['reports'])
    output=reports/'mining'/identifier
    processed=Path(cfg['paths']['processed'])/'mining'/identifier
    cfg['paths'].update(reports=str(output),processed=str(processed),models=str(processed/'models'))
    result={'run_id':identifier,'created_at':utcnow(),'synthetic':cfg['synthetic'],
            'status':'running','output':str(output),'processed':str(processed),'steps':{},
            'configuration':cfg,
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
            figure_target=published/'mining-figures'
            figure_target.mkdir(parents=True,exist_ok=True)
            for figure in (output/'figures').glob('*.png'):
                shutil.copy2(figure,figure_target/figure.name)
            text=(output/'results/MINING.md').read_text(encoding='utf-8')
            (published/'MINING.md').write_text(text.replace('../figures/','mining-figures/'),encoding='utf-8')
            atomic_json(reports/'results/mining-smoke.json' if cfg['synthetic'] else reports/'results/mining.json',result)
        except Exception as error:
            result.update(status='failed',failed_step=name,error_type=type(error).__name__,finished_at=utcnow())
            atomic_json(output/'run.json',result)
            raise
    return result
