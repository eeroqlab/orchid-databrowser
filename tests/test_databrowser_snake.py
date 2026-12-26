"""Snake scans, with and without a sweep that comes back by itself (``reverse=True``), as every orchid version stored
them: the reader, ``plain``, Copy Python and cached thumbnails. The readout counts the points as they are measured."""

import shutil

import numpy as np
import pytest
from zarro import open_vault

from orchid_databrowser import create_app, thumbs
from orchid_databrowser.runs import comes_back, open_run
from orchid_databrowser.store import Store

from databrowser_data import DATA, write_snake

X = [1.0, 2.0, 3.0]
ONE_WAY, THERE_AND_BACK = [10.0, 20.0, 30.0, 40.0], [10.0, 20.0, 30.0, 30.0, 20.0, 10.0]
IN_ORDER = np.arange(1.0, 19.0).reshape(3, 6)                      # the way there first on every row
TURNED = np.array([[1, 2, 3, 4], [8, 7, 6, 5], [9, 10, 11, 12]], dtype=float)


def test_comes_back():
    assert comes_back(THERE_AND_BACK) and comes_back([1.0, 2.0, 1.0])          # the turning point twice, or once
    assert not comes_back(ONE_WAY)
    assert not comes_back([1.0, 2.0, 1.0], [1.0, 2.0, 3.0])                    # every controller on the axis has to


@pytest.mark.parametrize("layout", [1, 2, 3])
@pytest.mark.parametrize("inner, want", [(THERE_AND_BACK, IN_ORDER), (ONE_WAY, TURNED)], ids=["reverse", "one way"])
def test_every_layout_reads_alike(tmp_path, layout, inner, want):
    run = open_run(write_snake(tmp_path / "r", X, inner, layout=layout))
    np.testing.assert_array_equal(run.values("n"), want)
    np.testing.assert_array_equal(run.read("n", (1, slice(None))), want[1])
    np.testing.assert_array_equal(run.to_xarray("n").values, want)


def test_layout_2_really_stored_the_two_halves_swapped(tmp_path):
    stored = open_vault(write_snake(tmp_path / "r", X, THERE_AND_BACK, layout=2)).values("n")
    np.testing.assert_array_equal(stored[1], IN_ORDER[1][::-1])


def test_a_turning_point_measured_once(tmp_path):
    run = open_run(write_snake(tmp_path / "r", X, [1.0, 2.0, 1.0], layout=2))
    np.testing.assert_array_equal(run.values("n"), np.arange(1.0, 10.0).reshape(3, 3))


@pytest.mark.parametrize("fill", [np.nan, 0.0])
@pytest.mark.parametrize("layout", [1, 2, 3])
@pytest.mark.parametrize("inner, row", [(THERE_AND_BACK, [1, 1, 0, 0, 0, 0]), (ONE_WAY, [0, 0, 1, 1])], ids=["reverse", "one way"])
def test_the_mask_of_a_stopped_run(tmp_path, layout, inner, row, fill):
    n = len(inner)
    run = open_run(write_snake(tmp_path / "r", X, inner, layout=layout, written=n + 2, fill=fill))
    np.testing.assert_array_equal(run.written_mask("n"), np.array([[1] * n, row, [0] * n], dtype=bool))


@pytest.mark.parametrize("inner", [THERE_AND_BACK, ONE_WAY], ids=["reverse", "one way"])
@pytest.mark.parametrize("written", [None, 8])
def test_plain_runs_read_the_same_in_zarro_alone(tmp_path, inner, written):
    path = write_snake(tmp_path / "r", X, inner, written=written, fill=0.0)
    run = open_run(path)
    assert run.plain
    np.testing.assert_array_equal(open_vault(path).values("n"), run.values("n"))


def test_which_older_snake_runs_are_plain(tmp_path):
    assert not open_run(write_snake(tmp_path / "a", X, THERE_AND_BACK, layout=2)).plain
    assert open_run(write_snake(tmp_path / "b", X, ONE_WAY, layout=2)).plain
    assert not open_run(write_snake(tmp_path / "c", X, ONE_WAY, layout=1)).plain
    # visiting order is the right order when every row comes back, and no recorded scan means raster
    assert open_run(write_snake(tmp_path / "d", X, THERE_AND_BACK, layout=1)).plain


@pytest.mark.parametrize("layout, opener", [(2, "from orchid_databrowser.runs import open_run"), (3, "from zarro import open_vault")])
def test_copy_python_gives_the_page_map(tmp_path, layout, opener):
    write_snake(tmp_path / "data" / "r", X, THERE_AND_BACK, layout=layout)
    client = create_app([tmp_path / "data"], store=Store(tmp_path / "home"), workers=1).test_client()
    plots = [{"type": "heat", "z": "n", "x": "y", "y": "x", "at": {}, "steps": []}]
    text = client.post("/api/plot/python", json={"root": 0, "path": "r", "plots": plots, "cursor": {}}).get_json()["text"]
    assert opener in text
    scope: dict = {}
    exec(compile(text, "<copied>", "exec"), scope)
    half = len(THERE_AND_BACK) // 2
    np.testing.assert_array_equal(scope["z1_forward"], IN_ORDER[:, :half])
    np.testing.assert_array_equal(scope["z1_backward"], IN_ORDER[:, ::-1][:, :half])


# ── thumbnails cached before the reader knew layout 3 ─────────────────

def old_thumb(run_dir) -> dict:
    """Cache a thumbnail as an older version left it (no ``reader`` in it)."""
    record = thumbs.compute(str(run_dir))
    del record["reader"]
    record["spec"] = {"kind": "heatmap", "readout": "n", "x": "y", "y": "x"}
    assert thumbs.write_cache(str(run_dir), record)
    return record


def cached(run_dir):
    q = thumbs.ThumbQueue(workers=0)
    return q.cached(str(run_dir))


@pytest.mark.parametrize("layout", [1, 2])
def test_old_thumbnails_of_swapped_runs_are_made_again_once(tmp_path, layout):
    run = write_snake(tmp_path / "r", X, THERE_AND_BACK, layout=layout)
    old = old_thumb(run)
    assert cached(run) is None
    new = thumbs.compute(str(run))
    assert new["spec"] == old["spec"]                              # the chosen preview is kept
    thumbs.write_cache(str(run), new)
    assert cached(run) == thumbs.read_cache(str(run))


def test_other_old_thumbnails_are_kept(tmp_path):
    line = tmp_path / "line"
    shutil.copytree(DATA / "2026-12-03/iceox/0001", line, ignore=shutil.ignore_patterns(".orchid"))
    for run in (write_snake(tmp_path / "a", X, ONE_WAY, layout=2), write_snake(tmp_path / "b", X, THERE_AND_BACK), line):
        old_thumb(run)
        assert cached(run) is not None, run
