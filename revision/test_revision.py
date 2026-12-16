"""Small deterministic checks. No course files needed."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits

from evaluate import SIZES, ic_metrics, performance, ranking, read_predictions, spread
from forecast import MONTHS, START, TEST, forecast, prepare


class RevisionTests(unittest.TestCase):
    def test_calendar(self):
        self.assertEqual(len(TEST), 140)
        self.assertEqual(str(MONTHS[START]), '2000-01')
        self.assertEqual(str(MONTHS[TEST.start + START - 1]), '2013-11')
        self.assertEqual(str(MONTHS[TEST.start + START]), '2013-12')
        self.assertEqual(str(MONTHS[TEST[-1] + START + 1]), '2025-08')

    def test_next_price_changes_label_but_not_signal_or_mask(self):
        rng = np.random.default_rng(10)
        pb, cap, prices = rng.uniform(1, 10, size=(3, 16, 10))
        pb[12, 0] = np.nan
        z, mask, ret, y = prepare(pb, cap, prices)
        self.assertFalse(mask[0, 0])
        np.testing.assert_allclose(ret[0], prices[13] / prices[12] - 1)
        expected = np.corrcoef(1 / pb[12, 1:], np.log(prices[13, 1:] / prices[12, 1:]))[0, 1]
        self.assertAlmostEqual(y[0, 0], expected)
        prices[13, 2] = np.nan
        altered, mask2, _, changed = prepare(pb, cap, prices)
        np.testing.assert_array_equal(z[0], altered[0])
        np.testing.assert_array_equal(mask[0], mask2[0])
        self.assertNotAlmostEqual(y[0, 0], changed[0, 0])

    def test_all_models_ignore_unknown_labels_and_future_features(self):
        rng = np.random.default_rng(11)
        x = rng.normal(size=(45, 12))
        y = rng.normal(size=45)
        with threadpool_limits(limits=1):
            first = forecast(x, y, 40)
            self.assertAlmostEqual(first[0], y[:40].mean())
            x[41:] = np.nan
            y[40:] = np.nan
            np.testing.assert_allclose(first, forecast(x, y, 40))

    def test_negative_single_and_weighted_directions(self):
        x = np.array([[1, 2, 3, 4], [0, 10, 0, 0], [0, 0, 0, 0]])
        ic = np.array([-.2, .1, 0])
        mask = np.array([True, True, True, False])
        np.testing.assert_array_equal(ranking(x, ic, mask, 'single'), [2, 1, 0])
        np.testing.assert_array_equal(ranking(x, ic, mask, 'weighted'), [2, 0, 1])
        self.assertEqual(len(set(SIZES)), 13)

    def test_no_reselection_for_missing_outcome(self):
        order = np.arange(4)
        ret = np.array([.1, .2, .3, np.nan])
        self.assertEqual(spread(order, ret, 1), (-.05, 1))
        with self.assertRaises(ValueError):
            spread(order, ret, 3)

    def test_drawdown_includes_initial_equity(self):
        _, _, _, total, drawdown = performance(np.array([-.2, .5]))
        self.assertAlmostEqual(total, .2)
        self.assertAlmostEqual(drawdown, -.2)

    def test_definition_of_positive(self):
        score = ic_metrics(np.array([0., -1, 1, 1]), np.array([0., 1, 1, -1]))
        np.testing.assert_allclose(score[3:], [.5, .5, .5, .5])

    def test_misaligned_predictions_fail(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.csv'
            path.write_text('signal,return_month,model\n2013-11,2014-01,RF\n')
            with self.assertRaisesRegex(ValueError, 'date or model'):
                read_predictions(path)


if __name__ == '__main__':
    unittest.main()
