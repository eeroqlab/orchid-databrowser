"""Heatmaps of a sweep that comes back (``reverse=True``) on the Plot page: how the sweep is split, what the server sends
for Both, Forward, Backward and Difference, its processing, Copy Python and previews; then, in headless Chrome, the two
halves as drawn, the Direction field, the cursor, pins, zooms and cuts on them, and what is saved."""

import asyncio
import json
import shutil
import threading
import urllib.parse
import urllib.request

import numpy as np
import pytest
import zarr

from orchid_databrowser import create_app, plot2d, process
from orchid_databrowser.runs import open_run
from orchid_databrowser.store import Store

from databrowser_data import write_snake, write_sweep
from test_databrowser_page import CHROME, _flow, chrome  # noqa: F401  (the headless Chrome fixture)

UP = np.linspace(-2, 2, 21)
LOOP = np.r_[UP, UP[::-1]]                                         # the turning point measured twice
ONCE = np.r_[UP, UP[-2::-1]]                                       # and once
T = np.linspace(1, 5, 5)
OUT = np.r_[T, T[::-1]]
FREQ = np.linspace(1e9, 2e9, 7)
RNG = np.random.default_rng(3)
HEAT = {"type": "heat", "z": "n", "x": "y", "y": "x"}
CUTS = [{"type": "line", "y": "n", "x": "y", "cut": True, "map": 0}, {"type": "line", "y": "n", "x": "x", "cut": True, "map": 0}]
STEPS = [{"op": "smooth", "window": 3, "along": "y"}, {"op": "derivative", "along": "y"}, {"op": "normalize"}]


def loop_run(run_dir, outer, inner, **kw):
    """A run of ``n`` over x and y with random values, NaN where not measured."""
    write_snake(run_dir, outer, inner, **kw)
    a = zarr.open_group(str(run_dir / "vault.zarr"), mode="r+")["n"]
    a[...] = np.where(np.isnan(a[...]), np.nan, RNG.normal(size=a.shape))
    return run_dir


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("directions") / "data"
    root.mkdir()
    loop_run(root / "inner", T, LOOP)
    loop_run(root / "once", T, ONCE)
    loop_run(root / "both", OUT, LOOP)
    loop_run(root / "plain", T, UP)
    loop_run(root / "log", T, np.r_[np.geomspace(1, 1e4, 9), np.geomspace(1e4, 1, 9)])
    loop_run(root / "there", T, LOOP, written=21)                         # stopped at the first turn
    write_sweep(root / "line", LOOP, {"a": {"kind": "scalar", "unit": "nA", "values": np.arange(42.0)}})
    write_sweep(root / "cube", LOOP, {"s": {"kind": "trace", "shape": (3, 7), "unit": "V", "values": RNG.normal(size=(42, 3, 7)),
                                             "trailing_dims": [{"name": "gate", "unit": "V", "values": [0.0, 1.0, 2.0]},
                                                               {"name": "freq", "unit": "Hz", "values": FREQ}]}})
    return root


@pytest.fixture(scope="module")
def raw(root):
    return lambda run: np.asarray(open_run(root / run).values("n"), dtype=np.float64)


def series(root, run, *plots, selected=0):
    head, arrays = plot2d.plot_series(open_run(root / run), list(plots), selected)
    return head["plots"], arrays


def planes(entry, arrays, key="z"):
    return [arrays[p[key]].reshape(entry["ny"], entry["nx"]) for p in entry["parts"]]


def copied(root, run, *plots, cursor=None):
    text = plot2d.python_text(str(root / run), open_run(root / run), list(plots), cursor)
    scope: dict = {}
    exec(compile(text, "<copied>", "exec"), scope)
    return text, scope


class TestSplit:
    @pytest.mark.parametrize("values, half", [
        (LOOP, 21), (ONCE, 21), (-LOOP, 21), ([0, 1, 0], 2), ([0, 1, 1, 0], 2), (np.r_[1, 10, 100, 100, 10, 1], 3)])
    def test_there_and_back(self, values, half):
        assert plot2d.there_and_back(values) == half

    @pytest.mark.parametrize("values", [
        UP, np.r_[LOOP, LOOP], [0, 1], [1, 1, 1, 1], [0, 1, 1, 1, 0], [0, 2, 1, 1, 2, 0], ["a", "b", "a"], [0, np.nan, 0], []],
        ids=["one way", "twice", "2 points", "constant", "standing still", "more turns", "labels", "nan", "empty"])
    def test_everything_else_is_one_sweep(self, values):
        assert plot2d.there_and_back(values) is None

    def test_the_page_hears_of_it_and_keeps_the_measured_values(self, root):
        d = {q["id"]: q for q in plot2d.describe(open_run(root / "inner"))["dims"]}
        assert d["y"]["half"] == 21 and d["y"]["n"] == 42 and d["y"]["values"] == LOOP.tolist()
        assert "half" not in d["x"]
        assert {s["n"] for s in plot2d.describe(open_run(root / "inner"))["stacks"]} == {5 * 42}

    def test_one_sweep_there_and_back_stays_on_the_1d_page(self, root):
        assert not plot2d.is_two_d(open_run(root / "line"))


class TestPlanes:
    @pytest.mark.parametrize("run", ["inner", "once"])
    def test_both_ways_on_the_same_coordinates(self, root, raw, run):
        [e], arrays = series(root, run, HEAT)
        there, back = planes(e, arrays)
        np.testing.assert_array_equal(there, raw(run)[:, :21])
        np.testing.assert_array_equal(back, raw(run)[:, ::-1][:, :21])
        np.testing.assert_array_equal(arrays[e["xs"]], UP)
        assert [p["name"] for p in e["parts"]] == ["forward", "backward"] and (e["nx"], e["ny"]) == (21, 5)

    def test_one_way_and_the_difference(self, root, raw):
        there, back = raw("inner")[:, :21], raw("inner")[:, :20:-1]
        for way, plane in (("forward", there), ("backward", back), ("difference", there - back), ("bogus", None)):
            [e], arrays = series(root, "inner", {**HEAT, "directions": {"x": way, "y": "forward"}})
            if plane is None:
                assert len(e["parts"]) == 2                                  # not a direction: both
                continue
            np.testing.assert_array_equal(planes(e, arrays), [plane])
            assert e["difference"] is (way == "difference")
            assert e["z_label"] == ("Δ n" if way == "difference" else "n")

    def test_a_difference_is_centred_on_0_and_never_log(self, root):
        [e], arrays = series(root, "inner", {**HEAT, "directions": {"x": "difference"}, "steps": [{"op": "offset_scale", "a": 0.1, "b": 9.0}]})
        assert np.nanmin(planes(e, arrays)[0]) > 0
        s = e["stats"]
        assert not s["positive"] and s["auto"] == {"map": "signed", "lo": -s["max"], "hi": s["max"]}

    def test_four_quadrants_when_both_axes_come_back(self, root, raw):
        [e], arrays = series(root, "both", HEAT)
        n = raw("both")
        for got, want in zip(planes(e, arrays), [n[:5, :21], n[:5, :20:-1], n[:4:-1, :21], n[:4:-1, :20:-1]], strict=True):
            np.testing.assert_array_equal(got, want)
        assert [p["name"] for p in e["parts"]] == ["y forward, x forward", "y backward, x forward", "y forward, x backward", "y backward, x backward"]
        [e], arrays = series(root, "both", {**HEAT, "directions": {"x": "difference", "y": "difference"}})
        np.testing.assert_allclose(planes(e, arrays)[0], (n[:5, :21] - n[:5, :20:-1]) - (n[:4:-1, :21] - n[:4:-1, :20:-1]))

    def test_steps_run_on_each_way_and_after_the_difference(self, root, raw):
        there, back = raw("inner")[:, :21], raw("inner")[:, :20:-1]
        run = lambda a: process.apply(STEPS, a, axes={"y": (1, UP), "x": (0, T)}, plane=(1, 0))
        [e], arrays = series(root, "inner", {**HEAT, "steps": STEPS})
        np.testing.assert_allclose(planes(e, arrays), [run(there), run(back)])
        [e], arrays = series(root, "inner", {**HEAT, "steps": STEPS, "directions": {"x": "difference"}})
        np.testing.assert_allclose(planes(e, arrays)[0], run(there - back))
        assert e["z_label"] == "dΔ n/dy"

    def test_cuts_have_both_ways_and_their_measurements(self, root, raw):
        ps, arrays = series(root, "inner", HEAT, *CUTS, selected=1)
        along, across = ps[1], ps[2]
        assert [p["z"] for p in along["parts"]] == [p["z"] for p in ps[0]["parts"]] == [p["z"] for p in across["parts"]]
        np.testing.assert_array_equal(arrays[along["x"]], UP)
        back = process.measure(raw("inner")[2, :20:-1], UP)
        assert along["parts"][1]["cut_measure"][2]["measure"]["at"] == back["at"]
        assert len(along["cut_measure"]) == 5 and along["cut_measure"][2]["measure"]["at"] == process.measure(raw("inner")[2, :21], UP)["at"]
        lo, hi = along["y_range"]
        assert lo < raw("inner").min() and hi > raw("inner").max()

    def test_the_extremes_say_which_way(self, root, raw):
        [e], _ = series(root, "inner", HEAT)
        n, m = raw("inner"), e["map_measure"]
        i, j = np.unravel_index(n.argmax(), n.shape)
        assert m["max"] == n.max() and (m["max_x"], m["max_y"]) == (LOOP[j], T[i])
        assert m["max_way"] == ("forward" if j < 21 else "backward")

    def test_a_way_back_not_measured_is_empty(self, root):
        for way in ("backward", "difference"):
            [e], arrays = series(root, "there", {**HEAT, "directions": {"x": way}})
            assert np.isnan(planes(e, arrays)[0]).all() and e["stats"]["min"] is None
        [e], arrays = series(root, "there", HEAT)
        assert np.isfinite(planes(e, arrays)[0][0]).all()

    def test_everything_else_keeps_the_measured_order(self, root, raw):
        ps, arrays = series(root, "inner", {**HEAT, "x": "stack:x,y", "y": "x"}, {"type": "line", "y": "n", "x": "stack:x,y"},
                            {"type": "multi", "y": "n", "x": "y", "per": "x"}, {"type": "line", "y": "n", "x": "y", "at": {"x": 1}},
                            {"type": "line", "y": "n", "x": "x", "at": {"y": 30}})
        assert not ps[0]["ok"]                                            # x is part of the stack
        np.testing.assert_array_equal(arrays[ps[1]["y"]], raw("inner").reshape(-1))
        np.testing.assert_array_equal(arrays[ps[2]["z"]], raw("inner").reshape(-1))
        np.testing.assert_array_equal(arrays[ps[3]["x"]], LOOP)
        np.testing.assert_array_equal(arrays[ps[4]["y"]], raw("inner")[:, 30])
        assert ps[4]["at_text"] == "y = 0.2 V backward"

    def test_a_slider_still_reaches_every_measured_slice(self, root):
        s = np.asarray(open_run(root / "cube").values("s"), dtype=np.float64)
        for i in (3, 38):
            [e], arrays = series(root, "cube", {"type": "heat", "z": "s", "x": "freq", "y": "gate", "at": {"x": i}, "directions": {"x": "forward"}})
            np.testing.assert_array_equal(planes(e, arrays)[0], s[i])


class TestCopyPython:
    @pytest.mark.parametrize("steps", [[], STEPS], ids=["raw", "steps"])
    @pytest.mark.parametrize("run", ["inner", "once", "both"])
    def test_gives_the_planes_of_the_page(self, root, run, steps):
        for directions in ({}, {"x": "forward"}, {"x": "backward"}, {"x": "difference"}, {"x": "difference", "y": "difference"}):
            plot = {**HEAT, "directions": directions, "steps": steps}
            [e], arrays = series(root, run, plot)
            _, scope = copied(root, run, plot)
            for part, z in zip(e["parts"], planes(e, arrays), strict=True):
                many = {a for a in "xy" if len({q[a] for q in e["parts"]}) > 1}
                name = "z1" + "".join(f"_{part[a]}" for a in "xy" if a in many)
                np.testing.assert_allclose(scope[name], z)

    def test_reads_as_plain_numpy(self, root):
        assert "z1_forward = n[:, :21]" in copied(root, "inner", HEAT)[0]
        assert "z1_backward = n[:, :20:-1]" in copied(root, "inner", HEAT)[0]
        assert "z1_backward = n[:, :19:-1]" in copied(root, "once", HEAT)[0]
        text = copied(root, "inner", {**HEAT, "directions": {"x": "difference"}})[0]
        assert "z1 = n[:, :21] - n[:, :20:-1]" in text and "Δ n (V)" not in text and "forward − backward" in text

    def test_cuts_at_the_cursor(self, root, raw):
        """The cursor counts as measured: 30 of 42 is on the way back, at the 11th value from the end of the way there."""
        _, s = copied(root, "inner", HEAT, *CUTS, cursor={"x": 3, "y": 30})
        np.testing.assert_array_equal(s["x2"], UP)
        np.testing.assert_array_equal(s["y2_backward"], raw("inner")[3, :20:-1])
        np.testing.assert_array_equal(s["y3_forward"], raw("inner")[:, 11])
        np.testing.assert_array_equal(s["y3_backward"], raw("inner")[:, 30])

    def test_an_ordinary_run_reads_as_before(self, root):
        text, scope = copied(root, "plain", HEAT, CUTS[0])
        assert "z1 = n[:, :]" in text and "forward" not in text and "_there" not in text


class TestPreview:
    def thumb(self, root, run, plot, *more):
        run = open_run(root / run)
        spec = json.loads(json.dumps(plot2d.spec_for(run, plot, [plot, *more])))
        return spec, *plot2d.spec_thumb(run, spec, 200)

    def test_both_ways_side_by_side_as_on_the_page(self, root, raw):
        spec, thumb, label = self.thumb(root, "inner", HEAT)
        assert spec["directions"] == {} and label == "n (saved preview)"
        np.testing.assert_array_equal(thumb["v"], process.auto_cells(raw("inner"))[0])          # mirrored: as measured
        spec, thumb, _ = self.thumb(root, "both", HEAT)
        np.testing.assert_array_equal(thumb["v"], process.auto_cells(raw("both"))[0])

    def test_the_direction_chosen(self, root, raw):
        there, back = raw("inner")[:, :21], raw("inner")[:, :20:-1]
        spec, thumb, label = self.thumb(root, "inner", {**HEAT, "directions": {"x": "difference", "y": "forward"}})
        assert spec["directions"] == {"x": "difference"} and label == "n · forward − backward (saved preview)"
        assert thumb["cmap"] == "signed" and thumb["lo"] == -thumb["hi"] and thumb["x"]["n"] == 21
        np.testing.assert_array_equal(thumb["v"], process.auto_cells(there - back, True)[0])
        _, thumb, _ = self.thumb(root, "inner", {**HEAT, "directions": {"x": "backward"}})
        np.testing.assert_array_equal(thumb["v"], process.auto_cells(back)[0])

    def test_other_previews_are_as_before(self, root, raw):
        assert "directions" not in plot2d.spec_for(open_run(root / "plain"), HEAT, [HEAT])
        spec, thumb, _ = self.thumb(root, "inner", {"type": "multi", "y": "n", "x": "y", "per": "x"})
        assert "directions" not in spec and np.shape(thumb["v"]) == (5, 42)


# ── the page ──

DRAWN = "(window.plotApp?.data && document.querySelector('.pc .js-plotly-plot') && document.querySelector('.pc-plot')._fullLayout) ? 1 : null"
FIRST = "(l => ({x: l.xaxis.range, y: l.yaxis.range, ticks: l.xaxis.ticktext, at: l.xaxis.tickvals, type: l.xaxis.type, titles: (l.annotations || []).map(a => a.text), title: l.xaxis.title.text}))(document.querySelector('.pc-plot')._fullLayout)"
STATE = "(p => [p.x, p.directions ?? null])(window.plotApp.s.plots[0])"
CHIP = "document.querySelector('.chip-map').innerHTML"
STEP = UP[1] - UP[0]


@pytest.fixture(scope="module")
def base(root, tmp_path_factory):
    from werkzeug.serving import make_server
    data = tmp_path_factory.mktemp("page") / "data"                           # opening a run on the page writes into it
    shutil.copytree(root, data)
    srv = make_server("127.0.0.1", 0, create_app([data], store=Store(tmp_path_factory.mktemp("home")), workers=1), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture
def page(base, request):
    if CHROME is None:
        pytest.skip("no Chrome to run the page in")
    pytest.importorskip("websockets")
    port = request.getfixturevalue("chrome")
    rid = json.load(urllib.request.urlopen(f"{base}/api/roots"))[0]["id"]

    def go(run, plots, *steps, until):
        """Open ``run`` with ``plots``, run each expression of ``steps``, and return ``until``."""
        url = f"{base}/plot?root={rid}&run={run}#s=" + urllib.parse.quote(json.dumps({"plots": plots}))
        settle = ("run", "new Promise(r => setTimeout(r, 250))")
        flow = [("go", url), ("until", DRAWN)]
        for s in steps:
            flow += [("run", s), settle]
        return asyncio.run(_flow(port, [*flow, ("until", until)]))
    return go


def choose(axis, what):
    return f"""document.querySelector('[data-fid="f-direction-{axis}"]').click();
        [...document.querySelectorAll('.menu .menu-opt')].find(o => o.textContent.startsWith('{what}')).click()"""


def pointer(u, v, kind="pointermove"):
    """A pointer event over the first plot at its axes' own coordinates."""
    return f"""(() => {{ const g = document.querySelector('.pc-plot'), r = g.getBoundingClientRect(), f = g._fullLayout, a = document.querySelector('.pc-area');
        const at = {{ clientX: r.left + f.xaxis._offset + f.xaxis.l2p({u}), clientY: r.top + f.yaxis._offset + f.yaxis.l2p({v}), bubbles: true, button: 0 }};
        for (const k of '{kind}'.split(' ')) (k === 'pointerup' ? window : a).dispatchEvent(new PointerEvent(k, at)); }})()"""


class TestPage:
    def test_both_ways_meet_at_the_turn(self, page):
        got = page("inner", [HEAT], until=FIRST)
        w = 4 + STEP
        assert got["x"] == pytest.approx([-w, w])
        assert got["titles"] == ["y (V) · forward", "y (V) · backward"] and got["title"] in ("", None)
        for u, text in zip(got["at"], got["ticks"]):                           # the same labels on both halves
            assert 2 + STEP / 2 - abs(u) == pytest.approx(float(text.replace("−", "-")), abs=1e-6)
        assert min(got["at"]) == pytest.approx(-max(got["at"]))

    def test_a_log_axis_folds_in_log10(self, page):
        got = page("log", [HEAT], until=FIRST)
        assert got["type"] == "linear" and got["x"] == pytest.approx([-4.5, 4.5])
        assert {"1", "10k"} <= set(got["ticks"])

    def test_the_cells_are_drawn_mirrored(self, page, raw):
        """The colour under each half's middle column is that of the value there."""
        look = """(() => { const c = [...window.plotApp ? document.querySelectorAll('.pc-map') : []][0], g = c.getContext('2d'), w = c.width, h = c.height, out = [];
            for (const k of [0, 5, 20, 21, 36, 41]) out.push([...g.getImageData(Math.floor((k + .5) / 42 * w), h - 3, 1, 1).data].slice(0, 3)); return out; })()"""
        n = raw("inner")
        got = page("inner", [{**HEAT, "cmap": "greys", "range": "full"}], until=look)
        light = [sum(c) for c in got]                                           # greys: light for low values
        order = [0, 5, 20, 21, 36, 41]
        assert np.argsort(light).tolist() == np.argsort(-n[0][order]).tolist()

    def test_the_field_is_under_an_axis_that_comes_back(self, page):
        form = "window.plotApp.openForm(0)"
        fields = "[...document.querySelectorAll('.pl-form [data-fid]')].map(b => b.dataset.fid).filter(f => /f-(x|y|direction-.)$/.test(f))"
        assert page("inner", [HEAT], form, until=fields) == ["f-x", "f-direction-x", "f-y"]
        assert page("both", [HEAT], form, until=fields) == ["f-x", "f-direction-x", "f-y", "f-direction-y"]
        assert page("plain", [HEAT], form, until=fields) == ["f-x", "f-y"]
        assert page("inner", [{"type": "multi", "y": "n", "x": "y", "per": "x"}], form, until=fields) == ["f-x"]

    def test_a_choice_is_drawn_saved_and_follows_a_swap(self, page):
        form = "window.plotApp.openForm(0)"
        assert page("inner", [HEAT], form, choose("x", "Forward"), until=STATE) == ["y", {"x": "forward"}]
        got = page("inner", [HEAT], form, choose("x", "Backward"), until=FIRST)
        assert got["title"] == "y (V)" and got["titles"] == [] and got["x"] == pytest.approx([-2 - STEP / 2, 2 + STEP / 2])
        assert page("inner", [HEAT], form, choose("x", "Difference"), "window.plotApp.swapAxes(0)", until=STATE) == ["x", {"y": "difference"}]
        assert page("inner", [HEAT], form, choose("x", "Difference"), choose("x", "Both"), until=STATE) == ["y", None]
        assert "forward" in page("inner", [HEAT], form, choose("x", "Forward"), until="decodeURIComponent(location.hash)")
        assert page("plain", [{**HEAT, "directions": {"x": "forward"}}], until=STATE) == ["y", None]
        sub = "document.querySelector('.pl-sub').textContent"
        assert page("inner", [{**HEAT, "directions": {"x": "difference"}}], until=sub) == "n · y × x, forward − backward"

    def test_the_cursor_shows_on_both_halves_with_both_values(self, page, raw):
        """5 cells past the turn is the 17th value, on the way back."""
        got = page("inner", [HEAT, *CUTS], pointer(4.5 * STEP, 3), until=f"[{CHIP}, document.querySelectorAll('.mx-v').length, window.plotApp.mc.pos.y]")
        there, back = raw("inner")[2, 16], raw("inner")[2, 25]
        assert got[1:] == [2, 25]
        text = got[0].replace("−", "-").split("<br>")
        assert text[0] == "y 1.2 V · x 3 V"
        assert float(text[1].split()[1]) == pytest.approx(there, rel=1e-3) and float(text[2].split()[1]) == pytest.approx(back, rel=1e-3)

    def test_the_cuts_draw_both_ways(self, page, raw):
        lines = "[...document.querySelectorAll('.pc-plot')].slice(1).map(g => g.data.map(t => [t.line.color, [...t.y]]))"
        along, across = page("inner", [HEAT, *CUTS], pointer(4.5 * STEP, 3), until=lines)
        n = raw("inner")
        assert [c for c, _ in along] == ["#80b9d9", "#0072B2"]                  # the way back lighter, the way there on top
        np.testing.assert_allclose(along[0][1], n[2, :20:-1], rtol=1e-6)
        np.testing.assert_allclose(along[1][1], n[2, :21], rtol=1e-6)
        np.testing.assert_allclose(across[0][1], n[:, 25], rtol=1e-6)
        np.testing.assert_allclose(across[1][1], n[:, 16], rtol=1e-6)
        legend = "document.querySelectorAll('.pc-legend')[0].textContent"
        assert page("inner", [HEAT, *CUTS], until=legend) == "forwardbackward"

    def test_measurements_follow_the_half_under_the_pointer(self, page):
        where = "document.querySelector('.rt-meas').textContent.match(/On the cut at .*$/)?.[0] ?? null"
        for u, way in ((-1, "forward"), (1, "backward")):
            assert page("inner", [HEAT, *CUTS], "window.plotApp.select(1)", pointer(u, 3), until=where) == f"On the cut at x 3 V, {way}."

    def test_a_pin_shows_on_both_halves_and_is_a_value(self, page):
        pin = pointer(1.5 * STEP, 3, "pointermove pointerdown pointerup")
        got = page("inner", [HEAT, *CUTS], pin, until="[window.plotApp.s.plots[0].pins, document.querySelectorAll('.pin-line.v').length, document.querySelectorAll('.pin-line.h').length]")
        assert got[0][0]["y"] == pytest.approx(UP[19]) and got[0][0]["x"] == 3 and got[1:] == [2, 1]

    def test_a_zoom_in_one_half_shows_the_same_values_on_both(self, page):
        zoom = "Plotly.relayout(document.querySelector('.pc-plot'), {'xaxis.range[0]': %s, 'xaxis.range[1]': %s})"
        both = f"[window.plotApp.s.zoom.y, {FIRST}.x, document.querySelectorAll('.pc-plot')[1]._fullLayout.xaxis.range]"
        end = 2 + STEP / 2
        for a, b, values in ((1, 2, [end - 2, end - 1]), (-2, -1, [end - 2, end - 1]), (-0.5, 1.5, [end - 1.5, end])):
            kept, folded, cut = page("inner", [HEAT, *CUTS], zoom % (a, b), until=both)
            assert kept == pytest.approx(values) and cut == pytest.approx(values)
            w = values[1] - values[0]
            assert folded == pytest.approx([-w, w])

    def test_the_arrow_keys_go_on_through_the_turn(self, page):
        key = "document.querySelector('.pc-area').dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true}))"
        start = "window.plotApp.setMapCursor({y: 19, x: 2})"
        assert page("inner", [HEAT], start, *[key] * 3, until="window.plotApp.mc.pos.y") == 22
        one = {**HEAT, "directions": {"x": "backward"}}                          # to the right is up in y: back in time
        assert page("inner", [one], "window.plotApp.setMapCursor({y: 30, x: 2})", key, until="window.plotApp.mc.pos.y") == 29

    def test_a_stacked_axis_keeps_the_exact_point(self, page):
        got = page("inner", [HEAT, {"type": "line", "y": "n", "x": "stack:x,y"}], pointer(4.5 * STEP, 3), until="window.plotApp.mc.pos['stack:x,y']")
        assert got == 2 * 42 + 25

    def test_a_way_back_not_measured_says_so(self, page):
        note = "document.querySelector('.pc .pc-why')?.textContent ?? 'none'"
        assert page("there", [{**HEAT, "directions": {"x": "difference"}}], until=note) == "The way back was not measured"
        live = "window.plotApp.data.status = null; window.plotApp.setMapCursor({y: 1})"
        assert page("there", [{**HEAT, "directions": {"x": "backward"}}], live, until=note) == "The way back is not measured yet"
        assert page("there", [HEAT], until=note) == "none"

    def test_csv_has_a_table_per_direction(self, page, raw):
        text = page("inner", [HEAT, CUTS[0]], pointer(1, 3), until="window.plotApp.csv()").split("\n\n")
        assert ["forward" in t.split("\n")[0] for t in text[:2]] == [True, False] and "backward" in text[1].split("\n")[0]
        first = [float(v) for v in text[1].split("\n")[1].split(",")]
        assert first == pytest.approx([-2, *raw("inner")[:, 41]], rel=1e-6)
        head = text[2].split("\n")[0]
        assert "n (V), forward" in head.replace('"', "") or "n, forward" in head
        assert "backward" in head

    @pytest.mark.parametrize("run, names", [("inner", ["forward", "backward"]), ("both", ["y→ x→", "y← x→", "y→ x←", "y← x←"])])
    def test_an_export_names_the_lines_of_a_cut(self, page, run, names):
        grab = "{ const o = URL.createObjectURL; URL.createObjectURL = b => { b.text().then(t => { window.svg = t; }); return o(b); }; }"
        svg = page(run, [HEAT, CUTS[0]], grab, "document.querySelector('[data-act=export]').click(); [...document.querySelectorAll('.menu .menu-opt')].find(o => o.textContent.includes('SVG')).click()", until="window.svg ?? null")
        assert all(f">{n}</text>" in svg for n in names)
