import math
import unittest

from simple_metric_counter import (
    CardinalityError,
    Counter,
    Histogram,
    InvalidLabelError,
)


class CounterTests(unittest.TestCase):
    def test_increment_default_amount(self):
        counter = Counter("requests")
        self.assertEqual(counter.inc(), 1.0)
        self.assertEqual(counter.inc(), 2.0)
        self.assertEqual(counter.get(), 2.0)

    def test_increment_with_labels_is_order_independent(self):
        counter = Counter("requests")
        counter.inc(labels={"method": "GET", "path": "/"})
        counter.inc(labels={"path": "/", "method": "GET"})
        self.assertEqual(counter.get({"method": "GET", "path": "/"}), 2.0)
        self.assertEqual(counter.series_count(), 1)

    def test_get_unseen_series_returns_zero(self):
        counter = Counter("requests")
        self.assertEqual(counter.get({"method": "GET"}), 0.0)

    def test_negative_increment_is_rejected(self):
        counter = Counter("requests")
        with self.assertRaises(ValueError):
            counter.inc(-1.0)

    def test_non_finite_increment_is_rejected(self):
        counter = Counter("requests")
        with self.assertRaises(ValueError):
            counter.inc(float("inf"))
        with self.assertRaises(ValueError):
            counter.inc(float("nan"))

    def test_cardinality_bound_is_enforced(self):
        counter = Counter("requests", max_series=2)
        counter.inc(labels={"method": "GET"})
        counter.inc(labels={"method": "POST"})
        with self.assertRaises(CardinalityError):
            counter.inc(labels={"method": "PUT"})
        self.assertEqual(counter.series_count(), 2)

    def test_cardinality_bound_allows_repeated_series(self):
        counter = Counter("requests", max_series=1)
        counter.inc(labels={"method": "GET"})
        counter.inc(labels={"method": "GET"})
        self.assertEqual(counter.get({"method": "GET"}), 2.0)

    def test_invalid_label_key_is_rejected(self):
        counter = Counter("requests")
        with self.assertRaises(InvalidLabelError):
            counter.inc(labels={"": "value"})
        with self.assertRaises(InvalidLabelError):
            counter.inc(labels={"method": ""})

    def test_snapshot_is_a_copy(self):
        counter = Counter("requests")
        counter.inc(labels={"method": "GET"})
        snap = counter.snapshot()
        counter.inc(labels={"method": "GET"})
        self.assertEqual(snap[(("method", "GET"),)], 1.0)
        self.assertEqual(counter.get({"method": "GET"}), 2.0)


class HistogramTests(unittest.TestCase):
    def test_observation_lands_in_first_matching_bucket(self):
        hist = Histogram("latency", buckets=[0.1, 0.5, 1.0])
        hist.observe(0.05)
        hist.observe(0.5)
        hist.observe(2.0)
        self.assertEqual(hist.bucket_counts(), [1, 1, 0, 1])
        self.assertEqual(hist.count(), 3)
        self.assertAlmostEqual(hist.sum(), 2.55)

    def test_infinite_bucket_is_appended(self):
        hist = Histogram("latency", buckets=[0.5])
        self.assertEqual(hist.buckets, (0.5, math.inf))

    def test_buckets_are_sorted(self):
        hist = Histogram("latency", buckets=[1.0, 0.1, 0.5])
        self.assertEqual(hist.buckets, (0.1, 0.5, 1.0, math.inf))

    def test_duplicate_buckets_are_rejected(self):
        with self.assertRaises(ValueError):
            Histogram("latency", buckets=[0.1, 0.1])

    def test_empty_buckets_are_rejected(self):
        with self.assertRaises(ValueError):
            Histogram("latency", buckets=[])

    def test_nan_observation_is_rejected(self):
        hist = Histogram("latency", buckets=[1.0])
        with self.assertRaises(ValueError):
            hist.observe(float("nan"))

    def test_cardinality_bound_is_enforced(self):
        hist = Histogram("latency", buckets=[1.0], max_series=1)
        hist.observe(0.5, labels={"route": "/"})
        with self.assertRaises(CardinalityError):
            hist.observe(0.5, labels={"route": "/health"})

    def test_unseen_series_returns_zeroes(self):
        hist = Histogram("latency", buckets=[1.0])
        self.assertEqual(hist.bucket_counts({"route": "/"}), [0, 0])
        self.assertEqual(hist.count({"route": "/"}), 0)
        self.assertEqual(hist.sum({"route": "/"}), 0.0)

    def test_labels_are_normalised(self):
        hist = Histogram("latency", buckets=[1.0])
        hist.observe(0.5, labels={"a": "1", "b": "2"})
        hist.observe(0.5, labels={"b": "2", "a": "1"})
        self.assertEqual(hist.count({"a": "1", "b": "2"}), 2)
        self.assertEqual(hist.series_count(), 1)


if __name__ == "__main__":
    unittest.main()
