"""Read-only descriptive analysis of the three approved Shajesh questions."""

import hashlib
import math
import textwrap
from pathlib import Path
from time import perf_counter

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd
from sqlalchemy import text

from src.db.connection import explained_errors, get_engine


QUERY = """
SELECT COALESCE(NULLIF(TRIM(country_code), ''), 'Missing') AS country,
       COALESCE(NULLIF(TRIM(collect_type), ''), 'Missing') AS collection,
       CASE
         WHEN order_date IS NULL OR first_order_datetime IS NULL THEN 'Missing'
         WHEN DATEDIFF(order_date, first_order_datetime) < 0 THEN 'Negative'
         WHEN DATEDIFF(order_date, first_order_datetime) = 0 THEN '0'
         WHEN DATEDIFF(order_date, first_order_datetime) <= 7 THEN '1–7'
         WHEN DATEDIFF(order_date, first_order_datetime) <= 30 THEN '8–30'
         WHEN DATEDIFF(order_date, first_order_datetime) <= 90 THEN '31–90'
         ELSE '91+'
       END AS tenure,
       CASE
         WHEN num_associated_customers IS NULL THEN 'Missing'
         WHEN num_associated_customers < 0 OR num_associated_customers <> FLOOR(num_associated_customers) THEN 'Invalid'
         WHEN num_associated_customers = 0 THEN '0'
         WHEN num_associated_customers = 1 THEN '1'
         WHEN num_associated_customers <= 5 THEN '2–5'
         ELSE '6+'
       END AS associated,
       CASE
         WHEN order_value IS NULL THEN 'Missing'
         WHEN order_value < 0 THEN 'Invalid'
         WHEN order_value < 2 THEN '<2'
         WHEN order_value < 5 THEN '2–<5'
         WHEN order_value < 10 THEN '5–<10'
         WHEN order_value < 20 THEN '10–<20'
         WHEN order_value < 50 THEN '20–<50'
         ELSE '50+'
       END AS value_sgd,
       CASE
         WHEN num_orders_last_50days IS NULL THEN 'Missing'
         WHEN num_orders_last_50days < 0 OR num_orders_last_50days <> FLOOR(num_orders_last_50days) THEN 'Invalid'
         WHEN num_orders_last_50days = 0 THEN '0'
         WHEN num_orders_last_50days = 1 THEN '1'
         WHEN num_orders_last_50days <= 5 THEN '2–5'
         WHEN num_orders_last_50days <= 10 THEN '6–10'
         ELSE '11+'
       END AS frequency,
       COUNT(*) AS orders,
       SUM(CASE WHEN is_fraud = 1 THEN 1 ELSE 0 END) AS fraud,
       SUM(CASE WHEN is_fraud IN (0, 1) THEN 0 ELSE 1 END) AS invalid_labels
FROM labelled_orders
GROUP BY 1, 2, 3, 4, 5, 6
"""

DIMENSIONS = {
    'tenure-country': ['country', 'tenure'],
    'association-value': ['country', 'value_sgd', 'associated'],
    'frequency-collection': ['collection', 'frequency'],
}
BANDS = {
    'tenure': ['0', '1–7', '8–30', '31–90', '91+', 'Missing', 'Negative'],
    'associated': ['0', '1', '2–5', '6+', 'Missing', 'Invalid'],
    'frequency': ['0', '1', '2–5', '6–10', '11+', 'Missing', 'Invalid'],
    'value_sgd': ['<2', '2–<5', '5–<10', '10–<20', '20–<50', '50+', 'Missing', 'Invalid'],
}
COUNTS = ['orders', 'fraud', 'invalid_labels']
TITLES = {
    'tenure-country': 'Fraud by customer tenure and country',
    'association-value': 'Fraud by associated customers and order value (SGD)',
    'frequency-collection': 'Fraud by recent order frequency and collection type',
}


def read_current():
    """Read a single grouped snapshot and close the session before charting."""
    engine = get_engine(timeout=5)
    started = perf_counter()
    try:
        with explained_errors(), engine.connect() as connection:
            schema = connection.exec_driver_sql('SELECT DATABASE()').scalar_one()
            connection.exec_driver_sql('SET SESSION MAX_EXECUTION_TIME = 90000')
            groups = pd.read_sql_query(text(QUERY), connection)
    finally:
        engine.dispose()
    if groups.empty:
        raise ValueError('labelled_orders returned no rows')
    return groups, {'database': schema, 'query_seconds': round(perf_counter() - started, 3),
                    **{key: int(groups[key].sum()) for key in COUNTS}}


def summarise(groups, dimensions):
    table = groups.groupby(dimensions, dropna=False, as_index=False)[COUNTS].sum()
    for key in dimensions:
        if key in BANDS:
            if not table[key].isin(BANDS[key]).all():
                raise ValueError(f'Unrecognised band in {key}')
            table[key] = pd.Categorical(table[key], categories=BANDS[key], ordered=True)
    table['labelled'] = table.orders - table.invalid_labels
    if (table[COUNTS].lt(0).any().any() or table.labelled.lt(table.fraud).any()):
        raise ValueError('Inconsistent fraud counts')
    table['fraud_rate'] = table.fraud.div(table.labelled.where(table.labelled.gt(0)))
    table['sparse'] = table.orders.lt(100)
    return table.sort_values(dimensions, ignore_index=True)


def supported_results(table, dimensions, limit=8):
    """Give logs a compact, reproducible result table with its denominators."""
    eligible = ~table['sparse'] & table.labelled.gt(0) & table.fraud_rate.notna()
    for dimension in dimensions:
        eligible &= ~table[dimension].isin(['Missing', 'Negative', 'Invalid'])
    ranked = table.loc[eligible].sort_values(
        ['fraud_rate', 'labelled', *dimensions],
        ascending=[False, False, *([True] * len(dimensions))]).head(limit)
    return [{**{column: str(row[column]) for column in dimensions},
             'orders': int(row.orders), 'fraud': int(row.fraud),
             'valid_labels': int(row.labelled), 'fraud_rate': float(row.fraud_rate)}
            for _, row in ranked.iterrows()]


def draw_analysis(table, report, chart_path, name):
    """Plot rates and valid-label support, with a shared scale across countries."""
    import seaborn as sns
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    from matplotlib.ticker import PercentFormatter

    dims = DIMENSIONS[name]
    countries = list(table.country.drop_duplicates()) if len(dims) == 3 else [None]
    columns = min(3, len(countries))
    rows = math.ceil(len(countries) / columns)
    single_country = len(dims) == 3 and len(countries) == 1
    figsize = (5 * columns, 4.4 * rows + 1.1) if len(dims) == 3 else (11, 5.6)
    fig, axes = plt.subplots(rows, columns, figsize=figsize, squeeze=False)
    try:
        for index, country in enumerate(countries):
            axis = axes.flat[index]
            subset = table.loc[table.country.eq(country)] if country is not None else table
            row_dimension, column_dimension = dims[-2:]
            indexed = subset.set_index([row_dimension, column_dimension])
            rates = indexed.fraud_rate.unstack(column_dimension)
            sparse = indexed['sparse'].unstack(column_dimension).reindex_like(rates)
            labelled = indexed.labelled.unstack(column_dimension).reindex_like(rates)
            orders = indexed.orders.unstack(column_dimension).reindex_like(rates)
            mask = rates.isna() | sparse.fillna(True).astype(bool)
            axis.set_facecolor('#e6e6e6')
            sns.heatmap(rates.astype(float), mask=mask, vmin=0, vmax=1,
                        cmap='YlOrRd', ax=axis, cbar=False, linewidths=.6,
                        linecolor='white')
            for y in range(len(rates)):
                for x in range(len(rates.columns)):
                    if pd.isna(orders.iloc[y, x]):
                        label, color = '-', '#555555'
                    elif bool(sparse.iloc[y, x]):
                        label, color = '<100', '#555555'
                    elif pd.isna(rates.iloc[y, x]):
                        label, color = 'No labels', '#555555'
                    else:
                        rate = float(rates.iloc[y, x])
                        label = f'{rate:.1%}\nn={int(labelled.iloc[y, x]):,}'
                        color = 'white' if rate >= .65 else '#202020'
                    axis.text(x + .5, y + .5, label, ha='center', va='center',
                              color=color, fontsize=8 if country is not None else 9)
            axis.set_title(str(country) if country is not None else '')
            axis.set_xlabel({'associated': 'Associated customer count',
                             'tenure': 'Days since first order',
                             'frequency': 'Orders in last 50 days'}[column_dimension])
            axis.set_ylabel({'country': 'Country', 'collection': 'Collection method',
                             'value_sgd': 'Order value (SGD)'}[row_dimension])
            axis.tick_params(axis='y', labelrotation=0)
        for axis in list(axes.flat)[len(countries):]:
            axis.set_visible(False)
        title = textwrap.fill(TITLES[name], width=43) if single_country else TITLES[name]
        fig.suptitle(f"{title}\n{int(table.orders.sum()):,} plotted orders | "
                     f"{int(table.fraud.sum()):,} fraud labels",
                     fontsize=14, y=.99)
        bottom = .22 if single_country else (.14 if len(dims) == 3 else .23)
        fig.subplots_adjust(left=.20 if single_country else .09,
                            right=.77 if single_country else .88,
                            bottom=bottom, top=.80 if single_country else .87,
                            wspace=.35, hspace=.58)
        color_axis = fig.add_axes([.82, .22, .02, .56] if single_country
                                 else [.91, .22, .015, .56])
        colorbar = fig.colorbar(ScalarMappable(norm=Normalize(0, 1), cmap='YlOrRd'),
                               cax=color_axis)
        colorbar.set_label('Fraud rate among valid labels', fontsize=9 if single_country else 10)
        if single_country:
            colorbar.ax.tick_params(labelsize=9)
        colorbar.ax.yaxis.set_major_formatter(PercentFormatter(1))
        legend = 'Cells show rate and n (valid labels). Grey: <100 source orders or no valid rate; -: absent.'
        caution = 'Descriptive snapshot associations; not causal effects or proven order-time signals.'
        if single_country:
            legend, caution = textwrap.fill(legend, 63), textwrap.fill(caution, 63)
        fig.text(.09, .035, legend + '\n' + caution, fontsize=8 if single_country else 9)
        fig.savefig(chart_path, dpi=140)
    finally:
        plt.close(fig)


def write_analysis(groups, report, folder, name):
    dims = DIMENSIONS[name]
    table = summarise(groups, dims)
    if any(int(table[key].sum()) != report[key] for key in COUNTS):
        raise ValueError('Analysis totals do not reconcile with grouped source')
    path = Path(folder) / name
    csv_path, chart_path = path.with_suffix('.csv'), path.with_suffix('.png')
    table.to_csv(csv_path, index=False)
    draw_analysis(table, report, chart_path, name)
    return {'analysis': name, 'groups': len(table), 'sparse_groups': int(table['sparse'].sum()),
            'orders': int(table.orders.sum()), 'fraud': int(table.fraud.sum()),
            'valid_labels': int(table.labelled.sum()),
            'supported_results': supported_results(table, dims),
            'table_sha256': hashlib.sha256(csv_path.read_bytes()).hexdigest(),
            'chart_sha256': hashlib.sha256(chart_path.read_bytes()).hexdigest()}
