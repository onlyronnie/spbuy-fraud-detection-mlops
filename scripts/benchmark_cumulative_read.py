"""Explicit read-only cumulative fetch benchmark; never runs during unittest discovery."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import time

from src.db.connection import get_engine


def profile_read(engine, statement_timeout_ms=60000):
    """Time client phases with the same columns and checks as the real reader."""
    import pandas as pd
    from sqlalchemy import text
    from src.db import training_data as data_source

    started = time.perf_counter()
    with engine.connect() as connection:
        connected = time.perf_counter()
        sql = str(data_source.DATASET_SQL).replace(
            'SELECT ', f'SELECT /*+ MAX_EXECUTION_TIME({int(statement_timeout_ms)}) */ ', 1)
        result = connection.execute(text(sql))
        executed = time.perf_counter()
        columns = list(result.keys())
        rows = result.fetchall()
        fetched = time.perf_counter()
    frame = pd.DataFrame.from_records(rows, columns=columns, coerce_float=True)
    del rows
    constructed = time.perf_counter()
    report = data_source.check_dataset(frame)
    frame[data_source.LABEL_COLUMN] = frame[data_source.LABEL_COLUMN].astype(int)
    validated = time.perf_counter()
    version = data_source.dataset_version(frame)
    versioned = time.perf_counter()
    profile = {'connect': connected - started, 'driver_execute': executed - connected,
               'driver_fetch_and_decode': fetched - executed,
               'dataframe_construction_and_connection_return': constructed - fetched,
               'validation': validated - constructed, 'canonical_version': versioned - validated,
               'total': versioned - started}
    return frame, version, report, {k: round(v, 6) for k, v in profile.items()}


def benchmark(engine, runs=2, statement_timeout_ms=60000):
    from sqlalchemy import text
    import src.db.training_data as data_source
    if runs < 1 or statement_timeout_ms < 1:
        raise ValueError('Positive repeat count and statement timeout required')
    observations = []
    first = None
    with engine.connect() as connection:
        compression = dict(connection.execute(text("SHOW SESSION STATUS LIKE 'Compression'")).all()).get('Compression')
    engine.dispose()
    for attempt in range(1, runs + 1):
        frame, version, report, phases = profile_read(engine, statement_timeout_ms)
        if first is None:
            first = version
        elif version != first:
            raise ValueError('Dataset changed between benchmark reads; do not compare timings as identical input')
        observations.append({'attempt': attempt, 'seconds': phases['total'], 'phases_seconds': phases,
            'rows': len(frame), 'dataset_version': version,
            'loaded_batches': {key: value['rows'] for key, value in report['batches'].items()}})
        print(f"Cumulative read {attempt}: {len(frame)} rows in {phases['total']:.3f} s", flush=True)
        del frame
    return {'observed_at_utc': datetime.now(timezone.utc).isoformat(), 'scope': 'read-only fetch/check/version benchmark',
            'environment': {'platform': platform.platform(), 'python': platform.python_version(),
                            'driver': engine.dialect.driver},
            'compression': compression, 'sql_view': 'labelled_orders', 'output_columns': data_source.OUTPUT_COLUMNS,
            'statement_timeout_ms': statement_timeout_ms, 'reads': observations,
            'dataset_version_stable': True, 'database_writes': False, 'full_etl_budget_verified': False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=['standard','compressed'],default='compressed')
    parser.add_argument('--runs',type=int,default=2)
    parser.add_argument('--statement-timeout-ms', type=int, default=60000)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Use a new evidence path')
    engine=get_engine(read_profile=args.profile)
    try:
        evidence=benchmark(engine,args.runs,args.statement_timeout_ms)
        evidence['read_profile']=args.profile
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open('x',encoding='utf-8') as handle:json.dump(evidence,handle,indent=2)
        print(json.dumps(evidence,indent=2))
    finally:engine.dispose()


if __name__=='__main__':
    main()
