"""Log scales on the Plot page: which coordinates Auto puts on a log scale and what the server sends of it, then, in
headless Chrome, the axes as drawn, the scale buttons, zooms linked between linear and log plots, values a log axis
can't show, and what is saved."""

import asyncio
import json
import threading
import urllib.parse
import urllib.request

import numpy as np
import pytest

from orchid_databrowser import create_app
from orchid_databrowser.process import auto_log, log_spaced
from orchid_databrowser.store import Store

from databrowser_data import DATA, write_snake, write_sweep
from test_databrowser_page import CHROME, _flow, chrome  # noqa: F401  (the headless Chrome fixture)

F = np.geomspace(1e3, 1e7, 13)
X = np.linspace(-1, 1, 41)


class TestRule:
    @pytest.mark.parametrize("values", [
        np.logspace(0, 3, 31), np.geomspace(1e7, 1e3, 50), np.r_[np.geomspace(1, 1e3, 20), np.geomspace(1e3, 1, 20)],
        np.array([float(f"{x:.3g}") for x in np.geomspace(1, 1e4, 60)]), np.array([1, 2, 5, 10, 20, 50, 100]),
        np.array([1, 10, 100, 1000]), np.geomspace(1e-9, 1e-3, 100).astype(np.float32), 2 ** np.arange(8),
    ], ids=["logspace", "falling", "there and back", "rounded", "1-2-5", "decades", "float32", "doubling"])
    def test_values_evenly_spaced_in_log(self, values):
        assert log_spaced(values)

    @pytest.mark.parametrize("values", [
        np.linspace(1, 10, 50), np.linspace(1e-3, 10, 101), np.linspace(-1, 1, 21), np.r_[0, np.geomspace(1, 1e3, 10)],
        -np.geomspace(1, 1e3, 10), np.geomspace(5, 5.2, 30), np.array([1, 10, 100]), np.arange(1, 30) ** 2, np.ones(9),
        np.array([]), np.array([1, 10, np.nan, 1000]), np.array(["a", "b", "c", "d"]), np.array([True, False] * 3),
    ], ids=["linear", "linear from near 0", "signed", "a 0 in front", "negative", "narrow", "3 points", "squares",
            "constant", "empty", "nan", "labels", "switch"])
    def test_everything_else_stays_linear(self, values):
        assert not log_spaced(values)

    def test_there_is_no_scale_to_choose_without_a_positive_value(self):
        assert auto_log([-3.0, -2.0, 0.0]) is None
        assert auto_log(X) is False and auto_log(F) is True


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    root = tmp_path_factory.mktemp("scales") / "data"
    root.mkdir()
    write_snake(root / "map", [1, 2, 3, 4], F)                                   # x linear, y log
    write_snake(root / "zero", [1, 2, 3], [0, 1, 10, 100, 1000, 1e7])
    write_sweep(root / "signed", X, {"a": {"kind": "scalar", "unit": "nA", "values": X ** 3},
                                     "b": {"kind": "scalar", "unit": "V", "values": X ** 2 + 0.01}})
    write_sweep(root / "log", F, {"a": {"kind": "scalar", "unit": "nA", "values": 1 / F}})
    return root


@pytest.fixture(scope="module")
def app(root, tmp_path_factory):
    return create_app([root, DATA], store=Store(tmp_path_factory.mktemp("home")), workers=1)


class TestServer:
    def describe(self, app, run, root=0):
        c = app.test_client()
        return c.get("/api/plot/run", query_string={"root": c.get("/api/roots").json[root]["id"], "path": run}).json

    def test_each_dimension_says_whether_auto_is_log(self, app):
        assert {d["id"]: d["log"] for d in self.describe(app, "map")["dims"]} == {"x": False, "y": True}

    def test_a_1d_sweep_too(self, app):
        assert [c["log"] for c in self.describe(app, "log")["controllers"]] == [True]
        assert [c["log"] for c in self.describe(app, "signed")["controllers"]] == [False]

    def test_time_has_none(self, app):
        run = self.describe(app, "2026-12-04/bluefors/0002", root=1)
        assert {d["id"]: d["log"] for d in run["dims"]}["time"] is None
        assert {c["id"]: c["log"] for c in run["controllers"]}["time"] is None


# ── the page ──

AXES = """[...document.querySelectorAll('.pc-plot')].map(g => [g._fullLayout.xaxis.type, g._fullLayout.yaxis.type])"""
RANGES = """[...document.querySelectorAll('.pc-plot')].map(g => g._fullLayout.xaxis.range)"""
DRAWN = "(window.plotApp?.data && document.querySelector('.pc .js-plotly-plot') && document.querySelector('.pc-plot')._fullLayout) ? 1 : null"
BUTTON = """(b => b ? {text: b.textContent, width: b.offsetWidth, says: b.title, fits: b.scrollWidth <= b.clientWidth} : 'none')(document.querySelector('[data-fid="f-scale-%s"]'))"""
HEAT = {"type": "heat", "z": "n", "x": "y", "y": "x"}
CUT = {"type": "line", "y": "n", "x": "y", "cut": True, "map": 0}


@pytest.fixture(scope="module")
def base(app):
    from werkzeug.serving import make_server
    srv = make_server("127.0.0.1", 0, app, threaded=True)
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


def pick(axis, what):
    return f"""document.querySelector('[data-fid="f-scale-{axis}"]').click();
        [...document.querySelectorAll('.menu .menu-opt')].find(o => o.textContent.startsWith('{what}')).click()"""


class TestPage:
    def test_auto_draws_log_coordinates_on_a_log_axis(self, page):
        assert page("map", [HEAT, CUT], until=AXES) == [["log", "linear"], ["log", "linear"]]

    def test_the_button_shows_the_scale_and_keeps_its_width(self, page):
        form = "window.plotApp.openForm(0)"
        got = [page("map", [HEAT], form, *steps, until=BUTTON % axis) for steps, axis in [
            ((), "x"), ((), "y"), ((pick("x", "Log"),), "x"), ((pick("x", "Linear"),), "x")]]
        assert [b["text"] for b in got] == ["Logauto", "Linearauto", "Log", "Linear"]
        assert len({b["width"] for b in got}) == 1 and all(b["fits"] for b in got)
        assert got[0]["says"] == "X axis scale: Log (auto)"

    def test_choices_are_saved_and_auto_removes_them(self, page):
        scales = "JSON.stringify(window.plotApp.s.plots.map(p => p.scales ?? null))"
        form = "window.plotApp.openForm(1)"
        both = (form, pick("x", "Linear"), pick("y", "Log"))
        assert json.loads(page("map", [HEAT, CUT], *both, until=scales)) == [None, {"x": "linear", "y": "log"}]
        assert json.loads(page("map", [HEAT, CUT], *both, pick("x", "Auto"), pick("y", "Linear"), until=scales)) == [None, None]
        assert "scales" in urllib.parse.unquote(page("map", [HEAT, CUT], *both, until="location.hash"))

    def test_a_choice_follows_a_swap_and_goes_with_another_quantity(self, page):
        plot = {"y": "b", "x": "x", "scales": {"y": "log", "x": "bogus"}}
        state = "(p => [p.x, p.y, p.scales ?? null])(window.plotApp.s.plots[0])"
        assert page("signed", [plot], until=state) == ["x", "b", {"y": "log"}]
        assert page("signed", [plot], "window.plotApp.swapAxes(0)", until=state) == ["b", "x", {"x": "log"}]
        change = ("window.plotApp.openForm(0)", "window.plotApp.formChange('y', 'a')")
        assert page("signed", [plot], *change, until=state) == ["x", "a", None]

    def test_swapping_a_map_leaves_no_old_scale_behind(self, page):
        state = "(p => [p.x, p.y, p.scales ?? null])(window.plotApp.s.plots[0])"
        assert page("map", [{**HEAT, "scales": {"x": "linear"}}], "window.plotApp.swapAxes(0)", until=state) == ["x", "y", {"y": "linear"}]

    def test_values_a_log_axis_leaves_out_are_counted(self, page):
        note = "document.querySelector('.pc-hid').textContent"
        assert page("signed", [{"y": "a", "x": "x", "scales": {"y": "log"}}], until=note) == "21 points ≤ 0 hidden"
        assert page("zero", [{**HEAT, "scales": {"x": "log"}}], until=note) == "1 column ≤ 0 hidden"
        assert page("zero", [HEAT], until=note) == ""

    def test_map_cells_end_at_the_geometric_mean(self, page):
        got = page("map", [HEAT], until=RANGES)[0]
        step = np.log10(F[1] / F[0])
        assert got == pytest.approx([3 - step / 2, 7 + step / 2])

    def test_a_zoom_links_linear_and_log_plots_in_values_and_settles(self, page):
        """Each plot's own answer to a linked zoom once set off the other's, for ever, when rounding made them differ."""
        plots = [{**HEAT, "scales": {"x": "log"}}, CUT]
        zoom = "window.plotApp.zoomTo('y', [%s, 6543210.123]); window.n = 0; { const z = window.plotApp.zoomTo; window.plotApp.zoomTo = (...a) => { window.n++; z(...a); }; }"
        log, lin, n, kept = page("zero", plots, zoom % 12.3, until=f"[...{RANGES}, window.n, window.plotApp.s.zoom.y]")
        assert log == pytest.approx(np.log10([12.3, 6543210.123])) and lin == pytest.approx([12.3, 6543210.123])
        assert n == 0 and kept == [12.3, 6543210.123]
        log, lin, n, kept = page("zero", plots, zoom % -100, until=f"[...{RANGES}, window.n, window.plotApp.s.zoom.y]")
        assert log == pytest.approx([0, np.log10(6543210.123)]) and lin == pytest.approx([-100, 6543210.123])
        assert n == 0 and kept[0] == -100

    def test_a_zoom_on_a_log_axis_is_kept_in_values(self, page):
        zoom = "Plotly.relayout(document.querySelector('.pc-plot'), {'xaxis.range[0]': 4, 'xaxis.range[1]': 6})"
        assert page("map", [HEAT, CUT], zoom, until="window.plotApp.s.zoom.y") == pytest.approx([1e4, 1e6])

    def test_no_button_for_an_index_or_a_waterfall(self, page):
        assert page("signed", [{"y": "b", "x": "x", "index": True}], "window.plotApp.openForm(0)", until=BUTTON % "x") == "none"
        multi = {"type": "multi", "y": "n", "x": "y", "per": "x", "waterfall": True, "scales": {"y": "log"}}
        assert page("map", [multi], "window.plotApp.openForm(0)", until=BUTTON % "y") == "none"
        assert page("map", [multi], until=AXES) == [["log", "linear"]]
        assert page("map", [{**multi, "waterfall": False}], until=AXES) == [["log", "log"]]
