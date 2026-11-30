"""Core implementation of bounded-cardinality counters and histograms.

Design notes
------------

* Cardinality is bounded per metric, not per label key.  A metric with N
  allowed label combinations will never allocate more than N entries.
* Labels are normalised into a sorted tuple of ``(key, value)`` pairs.  This
  makes ``{"a": "1", "b": "2"}`` and ``{"b": "2", "a": "1"}`` the same
  series, which is what a caller almost always wants and avoids a class of
  subtle double-counting bugs.
* Once the bound is reached, new label combinations are rejected with
  :class:`CardinalityError`.  Silently dropping them would hide a real
  operational problem (label explosion), so we make it loud.
* Histogram buckets are stored as a sorted tuple of upper bounds.  The final
  bucket is ``+inf``, matching the Prometheus convention, so ``count`` is
  always the number of observations and the sum of bucket counts is also
  the number of observations.
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "CardinalityError",
    "Counter",
    "Histogram",
    "InvalidLabelError",
]


LabelKey = Tuple[Tuple[str, str], ...]


class CardinalityError(ValueError):
    """Raised when a metric would exceed its configured cardinality bound."""


class InvalidLabelError(ValueError):
    """Raised when a label key or value is not a non-empty string."""


def _normalise_labels(labels: Optional[Mapping[str, str]]) -> LabelKey:
    """Return a deterministic, hashable representation of *labels*.

    Sorting the items makes the resulting key canonical, so two callers that
    pass the same labels in different insertion orders address the same
    series.  We reject empty strings because an empty label value is almost
    always a bug in the caller's instrumentation.
    """
    if not labels:
        return ()
    items: List[Tuple[str, str]] = []
    for key, value in labels.items():
        if not isinstance(key, str) or not key:
            raise InvalidLabelError("label keys must be non-empty strings")
        if not isinstance(value, str) or not value:
            raise InvalidLabelError("label values must be non-empty strings")
        items.append((key, value))
    items.sort()
    return tuple(items)


def _normalise_buckets(buckets: Iterable[float]) -> Tuple[float, ...]:
    """Validate and canonicalise histogram bucket upper bounds.

    Buckets must be strictly increasing and finite.  We append ``+inf`` if it
    is not already present so that the histogram is always complete.
    """
    cleaned: List[float] = []
    for bound in buckets:
        if isinstance(bound, bool) or not isinstance(bound, (int, float)):
            raise ValueError("bucket bounds must be numbers")
        bound = float(bound)
        if math.isnan(bound) or math.isinf(bound):
            raise ValueError("bucket bounds must be finite")
        cleaned.append(bound)
    cleaned.sort()
    for previous, current in zip(cleaned, cleaned[1:]):
        if previous == current:
            raise ValueError("bucket bounds must be distinct")
    if not cleaned:
        raise ValueError("at least one bucket bound is required")
    if cleaned[-1] != math.inf:
        cleaned.append(math.inf)
    return tuple(cleaned)


class Counter:
    """A monotonically increasing counter with bounded label cardinality.

    Parameters
    ----------
    name:
        Metric name, used for error messages and for the ``repr``.
    max_series:
        Maximum number of distinct label combinations.  Must be >= 1.
    """

    def __init__(self, name: str, max_series: int = 1024) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a non-empty string")
        if isinstance(max_series, bool) or not isinstance(max_series, int):
            raise ValueError("max_series must be an integer")
        if max_series < 1:
            raise ValueError("max_series must be at least 1")
        self.name = name
        self.max_series = max_series
        self._values: Dict[LabelKey, float] = {}

    def inc(self, amount: float = 1.0, labels: Optional[Mapping[str, str]] = None) -> float:
        """Increment the series identified by *labels* by *amount*.

        Returns the new value of the series.  Raises :class:`CardinalityError`
        if the label combination is new and the bound would be exceeded.
        """
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise ValueError("amount must be a number")
        amount = float(amount)
        if math.isnan(amount) or math.isinf(amount):
            raise ValueError("amount must be finite")
        if amount < 0:
            raise ValueError("counters can only increase")
        key = _normalise_labels(labels)
        if key not in self._values and len(self._values) >= self.max_series:
            raise CardinalityError(
                "counter %r would exceed max_series=%d" % (self.name, self.max_series)
            )
        new_value = self._values.get(key, 0.0) + amount
        self._values[key] = new_value
        return new_value

    def get(self, labels: Optional[Mapping[str, str]] = None) -> float:
        """Return the current value for *labels*, or 0.0 if unseen."""
        return self._values.get(_normalise_labels(labels), 0.0)

    def series_count(self) -> int:
        """Return the number of distinct label combinations currently tracked."""
        return len(self._values)

    def snapshot(self) -> Dict[LabelKey, float]:
        """Return a shallow copy of the internal series map.

        The keys are canonical label tuples.  Callers who need a plain dict
        keyed by label mappings can rebuild one from these tuples.
        """
        return dict(self._values)

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "Counter(name=%r, max_series=%r, series=%d)" % (
            self.name,
            self.max_series,
            len(self._values),
        )


class Histogram:
    """A histogram with bounded label cardinality.

    Observations are placed into the first bucket whose upper bound is
    greater than or equal to the observed value.  The final bucket is always
    ``+inf``, so every finite observation is counted exactly once.

    Parameters
    ----------
    name:
        Metric name, used for error messages and for the ``repr``.
    buckets:
        Iterable of finite upper bounds.  Must be non-empty and distinct.
    max_series:
        Maximum number of distinct label combinations.  Must be >= 1.
    """

    def __init__(
        self,
        name: str,
        buckets: Sequence[float],
        max_series: int = 1024,
    ) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a non-empty string")
        if isinstance(max_series, bool) or not isinstance(max_series, int):
            raise ValueError("max_series must be an integer")
        if max_series < 1:
            raise ValueError("max_series must be at least 1")
        self.name = name
        self.buckets = _normalise_buckets(buckets)
        self.max_series = max_series
        self._counts: Dict[LabelKey, List[int]] = {}
        self._sums: Dict[LabelKey, float] = {}
        self._totals: Dict[LabelKey, int] = {}

    def observe(self, value: float, labels: Optional[Mapping[str, str]] = None) -> None:
        """Record *value* in the series identified by *labels*.

        Raises :class:`CardinalityError` if the label combination is new and
        the bound would be exceeded.
        """
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("value must be a number")
        value = float(value)
        if math.isnan(value):
            raise ValueError("value must not be NaN")
        key = _normalise_labels(labels)
        if key not in self._counts and len(self._counts) >= self.max_series:
            raise CardinalityError(
                "histogram %r would exceed max_series=%d" % (self.name, self.max_series)
            )
        counts = self._counts.get(key)
        if counts is None:
            counts = [0] * len(self.buckets)
            self._counts[key] = counts
            self._sums[key] = 0.0
            self._totals[key] = 0
        index = 0
        for i, bound in enumerate(self.buckets):
            if value <= bound:
                index = i
                break
        else:  # pragma: no cover - +inf bucket guarantees this is unreachable
            index = len(self.buckets) - 1
        counts[index] += 1
        self._sums[key] += value
        self._totals[key] += 1

    def bucket_counts(self, labels: Optional[Mapping[str, str]] = None) -> List[int]:
        """Return a copy of the per-bucket counts for *labels*.

        The returned list has the same length as :attr:`buckets`.  An unseen
        series returns a list of zeros rather than raising, which mirrors the
        behaviour of :meth:`Counter.get`.
        """
        key = _normalise_labels(labels)
        counts = self._counts.get(key)
        if counts is None:
            return [0] * len(self.buckets)
        return list(counts)

    def sum(self, labels: Optional[Mapping[str, str]] = None) -> float:
        """Return the sum of all observations for *labels*."""
        return self._sums.get(_normalise_labels(labels), 0.0)

    def count(self, labels: Optional[Mapping[str, str]] = None) -> int:
        """Return the number of observations for *labels*."""
        return self._totals.get(_normalise_labels(labels), 0)

    def series_count(self) -> int:
        """Return the number of distinct label combinations currently tracked."""
        return len(self._counts)

    def __repr__(self) -> str:  # pragma: no cover - trivial
        return "Histogram(name=%r, buckets=%r, max_series=%r, series=%d)" % (
            self.name,
            self.buckets,
            self.max_series,
            len(self._counts),
        )
