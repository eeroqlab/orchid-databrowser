"""Sweeps that come back the way they went (orchid's ``reverse=True``: −2 … 2 … −2), one direction at a time.

A plot along such an axis shows the way there and the way back on the same coordinates, the way back turned around,
so that steps, measurements and pins each work on one direction alone. ``"directions": {"x": "forward"}`` on a plot
chooses ``forward``, ``backward`` or ``difference`` (forward − backward, taken before the steps); without it both
are shown. Used by the 1D page (plotdata) and the 2D page (plot2d)."""

from __future__ import annotations

import numpy as np

from .runs import comes_back

__all__ = ["WAYS", "as_measured", "chosen", "delta", "index_text", "one_way", "there_and_back", "ways_of"]

WAYS = {"forward": "forward", "backward": "backward", "difference": "forward − backward"}


def there_and_back(values) -> int | None:
    """How many values a sweep that goes there and back has on the way there (a turning point measured once belongs to
    both ways); None for any other sweep, as one that turns more than once. The same rule as orchid's live viewer."""
    v = np.asarray(values)
    if v.ndim != 1 or v.size < 3 or v.dtype.kind not in "fiu" or not comes_back(v):
        return None
    half = (v.size + 1) // 2
    steps = np.diff(v[:half].astype(np.float64))
    return half if (steps > 0).all() or (steps < 0).all() else None


def chosen(plot: dict) -> dict:
    """The directions a plot (or spec) asks for, by axis; only valid ones."""
    d = plot.get("directions")
    return {a: w for a, w in d.items() if a in ("x", "y") and isinstance(w, str) and w in WAYS} if isinstance(d, dict) else {}


def ways_of(plot: dict, a: str, half: int | None) -> list:
    """The directions shown along the plot's axis ``a``: ``[None]`` when it doesn't come back."""
    if half is None:
        return [None]
    way = chosen(plot).get(a)
    return [way] if way else ["forward", "backward"]


def one_way(a: np.ndarray, axis: int, half: int, way: str) -> np.ndarray:
    """One direction of an array along an axis that comes back, or forward − backward; the way back in the order of the
    way there."""
    n = a.shape[axis]
    there, back = (a[(slice(None),) * axis + (s,)] for s in (slice(0, half), slice(n - 1, n - 1 - half, -1)))
    return there if way == "forward" else back if way == "backward" else there - back


def index_text(way: str, n: int, half: int) -> str:
    """The numpy index of one direction, for Copy Python."""
    return f":{half}" if way == "forward" else f":{n - 1 - half}:-1"


def as_measured(there: np.ndarray, back: np.ndarray, n: int) -> np.ndarray:
    """Both directions of a line in the order of measurement, ``n`` points: a turning point measured once is taken from
    the way there."""
    return np.concatenate([there, back[::-1][2 * there.size - n:]])


def delta(name: str, ways) -> str:
    return f"Δ {name}" if "difference" in ways else name
