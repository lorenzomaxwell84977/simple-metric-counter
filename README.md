# simple-metric-counter

Counters and histograms with bounded cardinality, standard library only.

```python
from simple_metric_counter import Counter, Histogram

requests = Counter("http_requests", max_series=100)
requests.inc(labels={"method": "GET", "status": "200"})
requests.inc(labels={"status": "200", "method": "GET"})  # same series
assert requests.get({"method": "GET", "status": "200"}) == 2.0

latency = Histogram("request_latency", buckets=[0.1, 0.5, 1.0])
latency.observe(0.05, labels={"route": "/"})
latency.observe(2.0, labels={"route": "/"})
assert latency.bucket_counts({"route": "/"}) == [1, 0, 0, 1]
assert latency.count({"route": "/"}) == 2
```

## Why this exists

Instrumentation code is usually written once and then forgotten, so the label
set tends to grow quietly until a single metric has tens of thousands of
series and the process runs out of memory.  This library makes the bound
explicit: you choose `max_series` up front, and the metric raises
`CardinalityError` instead of allocating a new series past that point.  The
trade-off is that a misconfigured bound will surface as an exception on the
hot path rather than as a slow leak; in practice that is the failure mode you
want, because it is visible immediately.

Labels are normalised into a sorted tuple of `(key, value)` pairs, so
`{"a": "1", "b": "2"}` and `{"b": "2", "a": "1"}` address the same series.
Empty label keys or values are rejected with `InvalidLabelError`.

## The awkward edge

Histogram buckets are sorted and a `+inf` bucket is appended automatically.
That means `Histogram("h", buckets=[1.0, 0.1])` has `buckets == (0.1, 1.0, inf)`,
and `bucket_counts()` always returns `len(buckets)` entries.  If you pass
`+inf` yourself it is not duplicated, but you cannot pass `NaN` or duplicate
bounds.  The final bucket is inclusive, so an observation exactly equal to a
bound goes into that bucket, not the next one.

## Exports

- `Counter(name, max_series=1024)`
  - `inc(amount=1.0, labels=None) -> float`
  - `get(labels=None) -> float`
  - `series_count() -> int`
  - `snapshot() -> dict`
- `Histogram(name, buckets, max_series=1024)`
  - `observe(value, labels=None) -> None`
  - `bucket_counts(labels=None) -> list[int]`
  - `sum(labels=None) -> float`
  - `count(labels=None) -> int`
  - `series_count() -> int`
- `CardinalityError`, `InvalidLabelError`

## Performance

The window keeps a bounded buffer, so `push` is constant time and memory does not
grow with the length of the stream. `peak` and `trough` are linear in the window
size, which is the trade that keeps `push` cheap.

