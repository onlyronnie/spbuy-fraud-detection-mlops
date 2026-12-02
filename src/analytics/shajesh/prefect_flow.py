"""Serve the independent local analytics deployment with Prefect 3."""

import json
from pathlib import Path
from urllib.parse import urlsplit

from prefect import flow, get_run_logger, task
from prefect.context import get_run_context
from prefect.settings import PREFECT_API_URL

from src.analytics.shajesh.analysis import read_current, write_analysis


@task(name='Read current RDS groups', retries=1, retry_delay_seconds=2, persist_result=False)
def fetch_groups():
    groups, receipt = read_current()
    get_run_logger().info('Read %s orders, %s fraud, %s invalid labels from %s in %.3fs',
                          receipt['orders'], receipt['fraud'], receipt['invalid_labels'],
                          receipt['database'], receipt['query_seconds'])
    return groups, receipt


@task(name='Build and save analysis', persist_result=False)
def save_analysis(groups, receipt, folder, name):
    stats = write_analysis(groups, receipt, folder, name)
    get_run_logger().info('%s', json.dumps(stats))
    for result in stats['supported_results']:
        get_run_logger().info('%s supported group: %s', name, json.dumps(result))
    get_run_logger().info('Supported groups are descriptive; complete results are in %s',
                          str(Path(folder) / f'{name}.csv'))
    return stats


@flow(name='shajesh-fraud-analytics', persist_result=False)
def analytics(output_root='artifacts/analytics/shajesh'):
    folder = Path(output_root).resolve() / str(get_run_context().flow_run.id)
    folder.mkdir(parents=True, exist_ok=False)
    groups, receipt = fetch_groups()
    results = []
    for name in ('tenure-country', 'association-value', 'frequency-collection'):
        results.append(save_analysis.with_options(name=name)(groups, receipt, folder, name))
    (folder / 'receipt.json').write_text(json.dumps({**receipt, 'analyses': results}, indent=2),
                                         encoding='utf-8')
    get_run_logger().info('Saved the three analyses in %s', folder)


if __name__ == '__main__':
    api = urlsplit(PREFECT_API_URL.value() or '')
    if api.scheme != 'http' or api.hostname not in ('localhost', '127.0.0.1', '::1'):
        raise SystemExit('Set PREFECT_API_URL to the localhost Prefect server API')
    analytics.serve(name='shajesh-analytics')
