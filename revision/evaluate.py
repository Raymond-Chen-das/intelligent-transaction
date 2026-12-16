"""Evaluate forecasts on identical signals, universes, and leg sizes."""
import argparse
import csv
from pathlib import Path

import numpy as np
from sklearn.metrics import accuracy_score, precision_recall_fscore_support

from forecast import FACTORS, HERE, MODELS, MONTHS, START, TEST, load_data, write_csv

SIZES = (105, 53, 21, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1)
RULES = ('single', 'weighted')


def read_predictions(path):
    with path.open(encoding='utf-8', newline='') as fh:
        rows = list(csv.DictReader(fh))
    expected = [(str(MONTHS[t+START]), str(MONTHS[t+START+1]), name)
                for t in TEST for name in MODELS]
    if [(r['signal'], r['return_month'], r['model']) for r in rows] != expected:
        raise ValueError('Mismatched date or model keys')
    values = np.array([[float(r[f]) for f in FACTORS] for r in rows])
    if not np.isfinite(values).all():
        raise ValueError('Non-finite forecast')
    return values.reshape(len(TEST), len(MODELS), len(FACTORS))


def ic_metrics(y, pred):
    true, estimated = y.ravel() > 0, pred.ravel() > 0
    p, r, f, _ = precision_recall_fscore_support(true, estimated, average='binary',
                                                zero_division=np.nan)
    return (len(true), np.mean(np.abs(pred-y)), np.mean((pred-y)**2)**.5,
            accuracy_score(true, estimated), p, r, f)


def ranking(features, signal, eligible, rule):
    candidates = np.flatnonzero(eligible)
    if rule == 'single':
        j = np.argmax(np.abs(signal))
        score = features[j] * signal[j]
    elif rule == 'weighted':
        score = signal @ features
    else:
        raise ValueError(rule)
    # Stock codes were sorted before training. Break ties in that order.
    return candidates[np.argsort(score[candidates], kind='stable')]


def spread(order, returns, n):
    if n < 1 or n * 2 > len(order):
        raise ValueError('Cannot form disjoint legs')
    selected = returns[np.r_[order[-n:], order[:n]]]
    missing = np.isnan(selected)
    marked = np.where(missing, 0.0, selected)
    return (marked[:n].mean() - marked[n:].mean()) / 2, missing.sum()


def performance(ret):
    volatility = ret.std(ddof=1)
    ratio = np.sqrt(12) * ret.mean() / volatility if volatility else np.nan
    if (ret <= -1).any():
        return len(ret), ret.mean(), ratio, np.nan, np.nan
    equity = np.r_[1., np.cumprod(1 + ret)]
    return len(ret), ret.mean(), ratio, equity[-1]-1, (equity/np.maximum.accumulate(equity)-1).min()


def evaluate(folder, output):
    pred = read_predictions(output / 'forecasts.csv')
    z, eligible, returns, y = load_data(folder)
    np.testing.assert_allclose(pred[:, 0], np.array([y[:t].mean(axis=0) for t in TEST]),
                               rtol=1e-10, atol=1e-12)
    ic_rows, perf_rows = [], []
    for j, model in enumerate(MODELS):
        for k, factor in enumerate((*FACTORS, 'pooled')):
            col = k if k < len(FACTORS) else slice(None)
            ic_rows.append([model, factor, *ic_metrics(y[list(TEST), col], pred[:, j, col])])
        for rule in RULES:
            orders = [ranking(z[t], pred[i, j], eligible[t], rule) for i, t in enumerate(TEST)]
            for n in SIZES:
                ret, missing = np.array([spread(order, returns[t], n)
                                         for order, t in zip(orders, TEST)]).T
                perf_rows.append([model, rule, n, *performance(ret), int(missing.sum())])
    write_csv(output / 'ic_metrics.csv',
              ['model', 'factor', 'n', 'mae', 'rmse', 'accuracy', 'precision', 'recall', 'f1'],
              ic_rows)
    write_csv(output / 'portfolio_metrics.csv',
              ['model', 'rule', 'per_leg', 'months', 'monthly_mean', 'annualized_sharpe_rf0',
               'cumulative', 'max_drawdown', 'missing_marks'], perf_rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', type=Path, default=HERE.parent)
    parser.add_argument('--output', type=Path, default=HERE)
    args = parser.parse_args()
    evaluate(args.data, args.output)
