"""simple-metric-counter: counters and histograms with bounded cardinality.

This package intentionally exposes a small surface: two classes and two
exceptions.  The bounded cardinality is enforced at label level, which keeps
memory predictable and makes the library safe to use on hot paths where an
unbounded label set would otherwise grow without limit.
"""

from .core import (
    CardinalityError,
    Counter,
    Histogram,
    InvalidLabelError,
)

__all__ = [
    "CardinalityError",
    "Counter",
    "Histogram",
    "InvalidLabelError",
]

__version__ = "0.1.0"
