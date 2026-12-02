"""Run directories shared by the warehouse mining notebooks."""
from datetime import datetime, timezone

from utils.config import ROOT, load_config


def start_run(experiment):
    """Keep each notebook execution's tables, features and models together by run ID."""
    cfg = load_config()
    paths = cfg['paths']
    warehouse = ROOT / paths['warehouse']
    if not warehouse.is_file():
        raise FileNotFoundError(warehouse)

    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    reports = ROOT / paths['reports'] / 'mining' / experiment / run_id
    processed = ROOT / paths['processed'] / 'mining' / experiment / run_id
    paths.update(warehouse=str(warehouse), reports=str(reports),
                 processed=str(processed), models=str(processed / 'models'))
    results = reports / 'results'
    results.mkdir(parents=True)
    print(f'{warehouse.name} · Run {run_id}')
    return cfg, results
