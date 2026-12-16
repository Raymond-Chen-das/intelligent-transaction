"""Month-keyed IC experiment. The root-level course scripts are not dependencies."""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from openpyxl import load_workbook
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from threadpoolctl import threadpool_limits
from xgboost import XGBRegressor

HERE = Path(__file__).resolve().parent
MONTHS = np.arange('1999-01', '2025-09', dtype='datetime64[M]')
FACTORS = ('bm', 'size', 'mom')
MODELS = ('History', 'OLS', 'RF', 'MLP', 'XGBoost')
START = 12  # first 12-1 momentum signal
FIRST = list(MONTHS).index(np.datetime64('2013-12'))
TEST = range(FIRST - START, len(MONTHS) - 1 - START)
SEED = 42


def read_panel(filename, sheet):
    """Require unique stock keys and an unbroken monthly calendar."""
    workbook = load_workbook(filename, read_only=True, data_only=True, keep_links=False)
    try:
        rows = workbook[sheet].values
        header = next(rows)
        if tuple(header[2:]) != tuple(str(m).replace('-', '/') for m in MONTHS):
            raise ValueError(f'{sheet}: unexpected month keys')
        data = {}
        for row in rows:
            code = str(row[0]).strip()
            if row[0] is None or not code.isalnum() or code in data:
                raise ValueError(f'{sheet}: invalid or duplicate code {code}')
            data[code] = [float(v) if v not in (None, '') else np.nan for v in row[2:]]
    finally:
        workbook.close()
    codes = sorted(data)
    panel = np.array([data[k] for k in codes]).T
    panel[panel <= 0] = np.nan
    return codes, panel


def prepare(pb, cap, price):
    """Compute X without forward masks. Use valid pairs only for realized IC."""
    raw = np.stack([1 / pb[12:], np.log10(cap[12:] * 1e6),
                    np.log(price[11:-1] / price[:-12])], axis=1)
    raw = raw[:-1]  # no realized return for the final signal
    eligible = np.isfinite(raw).all(axis=1) & np.isfinite(price[12:-1])
    median = np.nanmedian(raw, axis=2, keepdims=True)
    filled = np.where(np.isfinite(raw), raw, median)
    z = (filled - filled.mean(axis=2, keepdims=True)) / filled.std(axis=2, keepdims=True)
    simple = price[13:] / price[12:-1] - 1
    target = np.empty(raw.shape[:2])
    for t in range(len(simple)):
        paired = eligible[t] & np.isfinite(simple[t])
        target[t] = np.corrcoef(raw[t][:, paired], np.log1p(simple[t, paired]))[:-1, -1]
    if not np.isfinite(z).all() or not np.isfinite(target).all():
        raise ValueError('Cannot compute features or IC')
    return z, eligible, simple, target


def load_data(folder):
    panels = [read_panel(folder / f'{name}.xlsx', sheet)
              for name, sheet in zip(FACTORS, ('股價淨值比', '市值', '收盤價'))]
    if not (panels[0][0] == panels[1][0] == panels[2][0]) or len(panels[0][0]) != 1051:
        raise ValueError('Inconsistent universe')
    return prepare(*(v for _, v in panels))


def forecast(x, y, t):
    """At close t the IC of t-1 just became observable."""
    train, labels, test = x[:t], y[:t], x[t:t+1]
    models = [
        LinearRegression(),
        RandomForestRegressor(n_estimators=100, max_depth=3, max_features='sqrt',
                              random_state=SEED, n_jobs=1),
        MLPRegressor(hidden_layer_sizes=(32, 16, 8), batch_size=32, shuffle=False,
                     random_state=SEED),
        XGBRegressor(n_estimators=100, max_depth=3, learning_rate=.05,
                     colsample_bytree=.4, max_bin=32, tree_method='hist',
                     random_state=SEED, n_jobs=1),
    ]
    predictions = [labels.mean()]
    for model in models:
        if isinstance(model, MLPRegressor):
            for _ in range(20):
                model.partial_fit(train, labels)
        else:
            model.fit(train, labels)
        predictions.append(model.predict(test)[0])
    return predictions


def run_factor(x, y, factor):
    predictions = []
    with threadpool_limits(limits=1):
        for i, t in enumerate(TEST):
            if i % 20 == 0:
                print(f'{factor} {i}/{len(TEST)}', flush=True)
            predictions.append(forecast(x, y, t))
    return predictions


def write_csv(path, fields, rows):
    with path.open('w', newline='', encoding='utf-8') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow(fields)
        writer.writerows(rows)


def train(folder, output):
    z, eligible, returns, y = load_data(folder)
    print('eligible range', eligible[list(TEST)].sum(1).min(),
          eligible[list(TEST)].sum(1).max(), 'missing next prices',
          (eligible[list(TEST)] & ~np.isfinite(returns[list(TEST)])).sum(), flush=True)
    with ProcessPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(run_factor, z[:, j], y[:, j], f) for j, f in enumerate(FACTORS)]
        predictions = np.stack([job.result() for job in jobs], axis=-1)
    if not np.isfinite(predictions).all():
        raise ValueError('Non-finite predictions')
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / 'forecasts.csv', ['signal', 'return_month', 'model', *FACTORS],
              ([MONTHS[t+START], MONTHS[t+START+1], model, *predictions[i, j]]
               for i, t in enumerate(TEST) for j, model in enumerate(MODELS)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=HERE.parent)
    parser.add_argument('--output', type=Path, default=HERE)
    args = parser.parse_args()
    train(args.data, args.output)
