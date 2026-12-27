"""The Plot page's own JavaScript, run in headless Chrome over the DevTools protocol (pytest runs no page JS
otherwise): what the page does with saved state it doesn't fully understand (polish-01 B1), with colours saved
before the Okabe–Ito palette (polish-01 X3), stacked axes, and Plot 1 as the run's preview in Browse. Skipped when Chrome or the ``websockets`` package isn't there."""

import asyncio
import json
import shutil
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from orchid_databrowser import create_app
from orchid_databrowser.store import Store

websockets = pytest.importorskip("websockets")

from databrowser_data import DATA  # noqa: E402  (the demo runs, written for this session)
RUN = "2026-12-03/iceox/0001"                                   # 1D: current and phase against Vgt
CUBE = "2026-12-04/iceox/0001"                                  # 2D: current over B × Vsd × Vgt
CHROMES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "google-chrome", "chromium", "chromium-browser"]
CHROME = next((c for c in CHROMES if shutil.which(c) or Path(c).is_file()), None)

pytestmark = pytest.mark.skipif(CHROME is None, reason="no Chrome to run the page in")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    from werkzeug.serving import make_server
    tmp = tmp_path_factory.mktemp("page")
    root = tmp / "data"
    for run in (RUN, CUBE):
        shutil.copytree(DATA / run, root / run, ignore=shutil.ignore_patterns(".orchid"))
    srv = make_server("127.0.0.1", 0, create_app([root], store=Store(tmp / "home"), workers=1), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    rid = json.load(urllib.request.urlopen(f"{base}/api/roots"))[0]["id"]
    yield {"base": base, "rid": rid, "run_dir": root / RUN}
    srv.shutdown()


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    prof = tmp_path_factory.mktemp("chrome")
    proc = subprocess.Popen([shutil.which(CHROME) or CHROME, "--headless=new", "--disable-gpu", "--no-first-run",
                             f"--user-data-dir={prof}", "--remote-debugging-port=0", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    port_file = prof / "DevToolsActivePort"
    for _ in range(100):
        if port_file.is_file() and port_file.read_text().strip():
            break
        time.sleep(0.1)
    else:
        proc.terminate()
        pytest.skip("Chrome didn't start its DevTools port")
    port = int(port_file.read_text().split()[0])
    yield port
    proc.terminate()
    proc.wait(timeout=10)


async def _flow(port, steps, timeout=20.0):
    """Run ``steps`` in one new tab, in order: ``("go", url)`` navigates, ``("run", expr)`` evaluates, ``("until",
    expr)`` polls the expression until it gives JSON other than null, ``("width", px)`` sizes the window. Returns the last ``until`` value."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
    tab = json.load(urllib.request.urlopen(req))
    try:
        async with websockets.connect(tab["webSocketDebuggerUrl"], max_size=20_000_000) as ws:
            n = 0

            async def send(method, **params):
                nonlocal n
                n += 1
                await ws.send(json.dumps({"id": n, "method": method, "params": params}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("id") == n:
                        return msg.get("result", {})

            value = None
            for kind, arg in steps:
                if kind == "go":
                    await send("Page.navigate", url=arg)
                elif kind == "width":
                    await send("Emulation.setDeviceMetricsOverride", width=arg, height=900, deviceScaleFactor=1, mobile=False)
                elif kind == "run":
                    await send("Runtime.evaluate", expression=arg, awaitPromise=True)
                else:
                    end = time.monotonic() + timeout
                    while True:
                        r = await send("Runtime.evaluate", expression=arg, returnByValue=True)
                        value = r.get("result", {}).get("value")
                        if value is not None:
                            break
                        if time.monotonic() > end:
                            raise AssertionError(f"the page never got to: {arg}")
                        await asyncio.sleep(0.05)
            return value
    finally:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{tab['id']}")


async def _page(port, url, until, timeout=20.0):
    """Open ``url`` in a new tab; poll the expression ``until`` (JSON, or null while not ready) and return it."""
    return await _flow(port, [("go", url), ("until", until)], timeout)


def open_plot(server, chrome, until, state=None, run=RUN):
    url = f"{server['base']}/plot?root={server['rid']}&run={run}"
    if state is not None:
        url += "#s=" + urllib.parse.quote(json.dumps(state))
    return asyncio.run(_page(chrome, url, until))


# The plots once the page has drawn them, with the toast's text while it shows (null until both are there).
READY = """(() => { const a = window.plotApp, t = document.querySelector('#toast');
  if (!a || !a.s || !document.querySelector('.pc .js-plotly-plot')) return null;
  return {plots: a.s.plots.map(p => ({y: p.y, color: p.color, steps: p.steps})), toast: t && t.classList.contains('show') ? t.textContent : ''}; })()"""
TOASTED = READY.replace("return {plots", "if (!t || !t.classList.contains('show')) return null; return {plots")


class TestSavedStateItDoesntKnow:
    def test_an_unknown_step_is_skipped_with_a_toast_and_the_others_kept(self, server, chrome):
        state = {"plots": [{"y": "current", "x": "Vgt", "steps": [
            {"op": "smooth", "on": True, "window": 7}, {"op": "deriv"}, {"op": "normalize", "on": False}]}]}
        got = open_plot(server, chrome, TOASTED, state)
        assert got["toast"] == "Skipped 1 step this version doesn’t know"
        assert got["plots"][0]["steps"] == [{"op": "smooth", "on": True, "window": 7}, {"op": "normalize", "on": False}]

    def test_a_step_with_settings_that_dont_fit_is_skipped_too(self, server, chrome):
        state = {"plots": [{"y": "current", "x": "Vgt", "steps": [
            {"op": "smooth", "on": True, "window": 0}, {"op": "background", "on": True, "mode": "cubic", "region": 15},
            {"op": "offset_scale", "on": True, "a": "x", "b": 0}, {"op": "derivative", "on": True}]}]}
        got = open_plot(server, chrome, TOASTED, state)
        assert got["toast"] == "Skipped 3 steps this version doesn’t know"
        assert [st["op"] for st in got["plots"][0]["steps"]] == ["derivative"]

    def test_fields_of_a_saved_plot_that_dont_fit_take_their_defaults(self, server, chrome):
        state = {"plots": [{"y": "current", "x": "Vgt", "draw": "spline", "color": "#123456", "index": "yes"}]}
        got = open_plot(server, chrome, READY, state)
        assert got["plots"][0]["color"] is None and got["toast"] == ""


class TestColoursSavedBeforeOkabeIto:
    def test_a_workspace_saved_with_the_old_ochre_opens_amber(self, server, chrome):
        ws = {"version": 3, "plots": [{"y": "current", "x": "Vgt", "color": "#AD7E00", "steps": []},
                                      {"y": "phase", "x": "Vgt", "color": "#9a5b2e", "steps": []},
                                      {"y": "current", "x": "Vgt", "color": "#56B4E9", "steps": []}], "sel": 0}
        folder = server["run_dir"] / ".orchid"
        folder.mkdir(exist_ok=True)
        (folder / "workspace.json").write_text(json.dumps(ws))
        try:
            got = open_plot(server, chrome, READY)
        finally:
            shutil.rmtree(folder)
        # same place in the list: ochre (2nd) -> amber, brown (7th) -> ink; a new colour is kept as it is
        assert [p["color"] for p in got["plots"]] == ["#E69F00", "#181817", "#56B4E9"]


class TestStackedAxes:
    # The map's x is Vsd ▸ Vgt: tick labels are the outer value only, never rotated, the unit in the title; every k-th
    # block start is labelled so the labels don't overlap, with a full separator at each; chips have no `#n ·` index.
    STATE = {"plots": [{"type": "heat", "z": "current", "x": "stack:Vsd,Vgt", "y": "B"},
                       {"type": "line", "y": "current", "x": "stack:Vsd,Vgt", "cut": True, "map": 0}], "sel": 0}
    LAID_OUT = """(() => { const gds = [...document.querySelectorAll('.pc .js-plotly-plot')], chip = document.querySelector('.chip-map');
      if (gds.length < 2 || !chip || !gds.every(g => g._fullLayout && g.layout.xaxis.ticktext)) return null;
      return {chip: chip.textContent, axes: gds.map(g => ({title: g.layout.xaxis.title.text, text: g.layout.xaxis.ticktext,
        vals: g.layout.xaxis.tickvals, angle: g.layout.xaxis.tickangle,
        full: g.layout.shapes.filter(s => !s.ysizemode).map(s => s.x0 + 0.5)}))}; })()"""

    def test_labels_title_separators_and_chip(self, server, chrome):
        got = open_plot(server, chrome, self.LAID_OUT, self.STATE, run=CUBE)
        assert "#" not in got["chip"] and got["chip"].startswith("Vsd 0 mV · Vgt 0 V · B 0.5 T · ")
        for ax in got["axes"]:
            assert ax["title"] == "Vsd (mV) ▸ Vgt" and ax["angle"] == 0
            assert ax["text"][0] == "−5" and all("mV" not in t for t in ax["text"])
            every = ax["vals"][1] // 41                                    # Vgt has 41 points per Vsd block
            assert every >= 1 and all(v % (41 * every) == 0 for v in ax["vals"])
            assert ax["full"] == [v for v in ax["vals"] if v > 0]       # full separators only at labelled starts


def plot_url(server, state, run=RUN):
    return f"{server['base']}/plot?root={server['rid']}&run={run}#s=" + urllib.parse.quote(json.dumps(state))


def saved_spec(server):
    f = server["run_dir"] / ".orchid" / "preview.json"
    return json.loads(f.read_text()).get("spec") if f.is_file() else None


class TestPlotOneIsThePreview:
    # Plot 1 is always the run's preview: no "Preview in Browse" in the right panel, a change of another plot writes
    # nothing, a change of Plot 1 does; Browse, back from the Plot page, shows the new thumbnail.
    STATE = {"plots": [{"y": "current", "x": "Vgt"}, {"y": "phase", "x": "Vgt"}], "sel": 1}
    SHOWN = "window.plotApp && document.querySelector('.pc .js-plotly-plot') ? !document.querySelector('.rt-prev') : null"
    SETTLED = "new Promise(r => setTimeout(() => r(1), 900))"           # past the page's 400 ms preview debounce

    @pytest.fixture(autouse=True)
    def no_preview(self, server):
        shutil.rmtree(server["run_dir"] / ".orchid", ignore_errors=True)
        yield
        shutil.rmtree(server["run_dir"] / ".orchid", ignore_errors=True)

    def test_only_a_change_of_plot_1_writes_the_preview(self, server, chrome):
        gone = asyncio.run(_flow(chrome, [("go", plot_url(server, self.STATE)), ("until", self.SHOWN),
                                          ("run", "plotApp.addStep('smooth')"), ("run", self.SETTLED)]))
        assert gone is True and saved_spec(server) is None                 # Plot 2 changed: nothing written
        asyncio.run(_flow(chrome, [("go", plot_url(server, {**self.STATE, "sel": 0})), ("until", self.SHOWN),
                                   ("run", "plotApp.addStep('derivative')"), ("run", self.SETTLED)]))
        spec = saved_spec(server)
        assert spec["q"] == "current" and [st["op"] for st in spec["steps"]] == ["derivative"]

    def test_browse_shows_the_new_preview_when_you_go_back(self, server, chrome):
        browse = f"{server['base']}/#root={server['rid']}&day={RUN.split('/')[0]}"
        thumb = f"(() => {{ const r = window.__browse?.thumbs.get('{RUN}'); return r ? JSON.stringify(r.source) : null; }})()"
        got = asyncio.run(_flow(chrome, [
            ("go", browse), ("until", thumb), ("run", "window.__kept = true"),
            ("run", f"location.href = {json.dumps(plot_url(server, {**self.STATE, 'sel': 0}))}"), ("until", self.SHOWN),
            ("run", "plotApp.addStep('derivative')"), ("run", "plotApp.back()"),
            ("until", thumb.replace("JSON.stringify(r.source) : null", "(JSON.stringify(r.source).includes('saved preview') ? "
                                    "{source: r.source, kept: !!window.__kept} : null) : null")),
        ]))
        assert "d/dVgt" in json.dumps(got["source"]) or "deriv" in json.dumps(got["source"]).lower(), got
        assert got["kept"] is True                                         # Browse came back from the page cache


# ── Browse polish-07: the left pane for busy labs, runs grouped by hour, one selection mark ──────────────────────

PROC = "kind: sweep\nname: {name}\nsweeps:\n- {{axis: 0, controller: x, n: 5, min: 0, max: 1, unit: V}}\nreadouts:\n- {{name: sig, kind: scalar, unit: mV}}\n"


def _run(root, rel, name, started, status="completed"):
    d = root / rel
    (d / "vault.zarr").mkdir(parents=True)
    (d / "vault.zarr" / "zarr.json").write_text("{}")
    (d / "procedure.yaml").write_text(PROC.format(name=name))
    (d / "metadata.yaml").write_text(f"started: '{started}'\nstatus: {status}\nduration_s: 30\n")


@pytest.fixture(scope="module")
def browse(tmp_path_factory):
    """A root with today (the page's own date) busy, yesterday, and one run a day back 40 days, plus a second
    root. Today on fridge `a`: a `rep` series 0001–0004 at 09:58, 09:59, 10:00, 10:01 (it crosses an hour), then
    0005–0006 `line` at 14:10 and 14:20 (0006 stopped); on `b`: 0001 at 14:30 (error), 0002 at 23:05."""
    from datetime import date, timedelta
    from werkzeug.serving import make_server
    tmp = tmp_path_factory.mktemp("browse")
    root, other = tmp / "lab", tmp / "other"
    today = date.today()
    t = lambda d, hm: f"{d.isoformat()}T{hm}:00-06:00"                                 # noqa: E731
    for i, hm in enumerate(["09:58", "09:59", "10:00", "10:01"], 1):
        _run(root, f"{today}/a/{i:04d}", "rep", t(today, hm))
    _run(root, f"{today}/a/0005", "line", t(today, "14:10"))
    _run(root, f"{today}/a/0006", "line", t(today, "14:20"), "stopped")
    _run(root, f"{today}/b/0001", "scan", t(today, "14:30"), "error")
    _run(root, f"{today}/b/0002", "scan", t(today, "23:05"))
    for k in range(1, 41):
        d = today - timedelta(days=k)
        _run(root, f"{d}/a/0001", "line", t(d, "11:00"))
    _run(other, f"{today}/a/0001", "line", t(today, "08:00"))
    srv = make_server("127.0.0.1", 0, create_app([root, other], store=Store(tmp / "home"), workers=0), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    roots = json.load(urllib.request.urlopen(f"{base}/api/roots"))
    yield {"base": base, "rid": roots[0]["id"], "other": roots[1]["id"], "today": today.isoformat(),
           "back35": (today - timedelta(days=35)).isoformat()}
    srv.shutdown()


def model_eval(server, chrome, body):
    """Run ``body`` (JS using ``m``, the Browse model module) on a blank Browse page; returns its JSON value."""
    run = f"import('/assets/js/model.js').then(m => {{ window.__t = JSON.stringify((() => {{ {body} }})()); }})"
    return asyncio.run(_flow(chrome, [("go", f"{server['base']}/assets/index.html"), ("run", run),
                                      ("until", "window.__t ? JSON.parse(window.__t) : null")]))


def R(path, started, **kw):
    day, fridge, rid = path.split("/")
    return {"path": path, "day": day, "fridge": fridge, "id": rid, "number": int(rid), "name": "p", "kind": "sweep",
            "status": "completed", "started": started, "series": None, **kw}


class TestBrowseModel:
    def test_day_names_today_yesterday_weekdays_then_dates(self, server, chrome):
        got = model_eval(server, chrome, """const t = '2026-12-16';
          return ['2026-12-16', '2026-12-15', '2026-12-14', '2026-12-10', '2026-12-09', '2026-11-30', '2026-12-17', '—']
            .map(d => m.dayLabel(d, t));""")
        assert got == [{"name": "Today", "date": "Wed 12-16"}, {"name": "Yesterday", "date": "Tue 12-15"},
                       {"name": "Monday", "date": "12-14"}, {"name": "Thursday", "date": "12-10"},
                       {"name": "2026-12-09", "date": ""}, {"name": "2026-11-30", "date": ""},
                       {"name": "2026-12-17", "date": ""}, {"name": "—", "date": ""}]
        # across a month and a year, and the browser's own date
        got = model_eval(server, chrome, """return [m.dayLabel('2026-12-31', '2027-01-01'), m.dayLabel('2026-12-28', '2027-01-01'),
          m.localToday(new Date(2026, 11, 16, 23, 59)), m.thin(6214), m.thin(312), m.thin(1234567)]""")
        assert got == [{"name": "Yesterday", "date": "Thu 12-31"}, {"name": "Monday", "date": "12-28"},
                       "2026-12-16", "6 214", "312", "1 234 567"]

    def test_one_day_groups_by_hour_and_a_fold_never_crosses_an_hour(self, server, chrome):
        runs = [R(f"2026-12-16/a/{i:04d}", f"2026-12-16T{hm}:00-06:00", series="S") for i, hm in
                enumerate(["09:58", "09:59", "10:00", "10:01", "10:02"], 1)]
        runs += [R("2026-12-16/b/0001", "2026-12-16T10:30:00-06:00"), R("2026-12-16/b/0002", "2026-12-16T14:00:00-06:00"),
                 R("2026-12-16/b/0003", None)]
        body = f"""const runs = {json.dumps(runs)};
          const out = s => m.sections(m.scopeRuns(runs, s, new Set()), s).map(sec => [sec.hour, m.items(sec, s, new Set(['S@10'])).map(it =>
            it.kind === 'series' ? ['fold', it.id, it.runs.map(r => r.id)] : [it.child ? 'child' : 'run', it.run.path])]);
          return {{day: out({{day: '2026-12-16'}}), oldest: out({{day: '2026-12-16', sort: 'oldest'}}).map(x => x[0]),
                  fridge: out({{day: '2026-12-16', fridge: 'a'}}).map(x => x[0]),
                  all: m.sections(runs, {{day: 'all'}}).map(s => [s.key, 'hour' in s]),
                  starred: m.byHour({{day: 'starred'}}), oneDay: m.byHour({{day: '2026-12-16'}})}};"""
        got = model_eval(server, chrome, body)
        day = dict((h, its) for h, its in got["day"])
        assert [h for h, _ in got["day"]] == [14, 10, 9, None]                 # newest hour first; no start time last
        assert day[9] == [["fold", "S@9", ["0002", "0001"]]]                   # 09:58 and 09:59: their own fold
        assert day[10] == [["run", "2026-12-16/b/0001"], ["fold", "S@10", ["0005", "0004", "0003"]],
                           ["child", "2026-12-16/a/0005"], ["child", "2026-12-16/a/0004"], ["child", "2026-12-16/a/0003"]]
        assert day[14] == [["run", "2026-12-16/b/0002"]] and day[None] == [["run", "2026-12-16/b/0003"]]
        assert got["oldest"] == [9, 10, 14, None] and got["fridge"] == [10, 9]
        assert got["all"] == [["2026-12-16/a", False], ["2026-12-16/b", False]]  # All days: by day and fridge, as before
        assert got["starred"] is False and got["oneDay"] is True

    def test_filter_counts_follow_the_day_or_fridge_and_the_other_filter(self, server, chrome):
        runs = [R("2026-12-16/a/0001", None), R("2026-12-16/a/0002", None, status="error"),
                R("2026-12-16/a/0003", None, kind="monitor"), R("2026-12-16/b/0001", None, status="stopped"),
                R("2026-12-16/b/0002", None, kind="monitor", status="error"), R("2026-12-15/a/0001", None)]
        body = f"""const runs = {json.dumps(runs)}, c = s => m.counts(m.scopeRuns(runs, s, new Set()), s);
          return [c({{day: '2026-12-16'}}), c({{day: '2026-12-16', fridge: 'a'}}), c({{day: '2026-12-16', status: 'error'}}),
                  c({{day: '2026-12-16', type: 'monitor'}}), c({{day: 'all'}}).type];"""
        day, fridge, error, monitor, alldays = model_eval(server, chrome, body)
        assert day["type"] == {"all": 5, "sweep": 3, "monitor": 2}
        assert day["status"] == {"all": 5, "completed": 2, "error": 2, "stopped": 1}
        assert fridge["type"] == {"all": 3, "sweep": 2, "monitor": 1} and fridge["status"] == {"all": 3, "completed": 2, "error": 1}
        assert error["type"] == {"all": 2, "sweep": 1, "monitor": 1}            # Type counts with Status = error applied
        assert error["status"]["all"] == 5                                     # its own counts don't apply itself
        assert monitor["status"] == {"all": 2, "completed": 1, "error": 1}
        assert alldays == {"all": 6, "sweep": 4, "monitor": 2}


def browse_url(b, **h):
    return f"{b['base']}/#" + urllib.parse.urlencode({"root": b["rid"], **h})


PANE = "document.querySelector('.day-list .day') && window.__browse?.runs.length ? true : null"


class TestLeftPane:
    def test_the_pane_reads_cards_places_days_then_show(self, browse, chrome):
        got = asyncio.run(_flow(chrome, [("go", browse_url(browse, day=browse["today"])), ("until", PANE), ("until", """(() => {
          const lp = document.querySelector('#left'), text = lp.innerText;
          const order = ['.root-card', '.fridge-card', '.places', '.days-head', '.day-list', '.lp-show'].map(s => lp.querySelector(s).getBoundingClientRect().top);
          const today = document.querySelector('.day-list .day');
          return {order, text: [text.includes('Data root'), text.includes('Quick access')],
                  card: document.querySelector('.root-card').innerText, places: [...document.querySelectorAll('.place')].map(p => p.innerText.replace(/\\s+/g, ' ')),
                  today: [today.getAttribute('role'), today.hasAttribute('aria-expanded'), today.offsetHeight, lp.querySelectorAll('.chev, .strip').length], names: [...document.querySelectorAll('.day-name')].slice(0, 3).map(e => e.textContent),
                  shown: document.querySelectorAll('.day-list .day').length, earlier: document.querySelector('.earlier')?.textContent,
                  tracks: [...document.querySelectorAll('.track')].map(t => [t.getAttribute('role'), [...t.querySelectorAll('.tseg')].map(s => s.getAttribute('aria-label'))])};
        })()""")]))
        assert got["order"] == sorted(got["order"]) and got["text"] == [False, False]
        name, sub = got["card"].split("\n")
        assert name.endswith("/lab") and sub == "local · 2 roots"
        assert got["places"] == ["Starred 0", "All days 48"]
        assert got["today"] == ["option", False, 34, 0] and got["names"] == ["Today", "Yesterday", got["names"][2]]
        assert got["shown"] == 14 and got["earlier"].startswith("Earlier: ") and got["earlier"].endswith(" ↓")
        assert got["tracks"][0] == ["radiogroup", ["All types, 8 runs", "Sweep, 8 runs", "Monitor, 0 runs"]]
        assert got["tracks"][1] == ["radiogroup", ["All statuses, 8 runs", "Done 6", "Stopped 1", "Error 1"]]

    def test_go_to_date_opens_a_day_five_weeks_back(self, browse, chrome):
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse, day=browse["today"])), ("until", PANE),
            ("run", "document.querySelector('.goto').click()"), ("until", "document.querySelector('.goto-pop') ? true : null"),
            ("run", f"""(() => {{ const want = '{browse['back35']}'.slice(0, 7);
               for (let i = 0; i < 3 && !document.querySelector('.goto-pop [data-day=\"{browse['back35']}\"]'); i++)
                 document.querySelector('.gp-nav[data-m=\"-1\"]').click();
               document.querySelector('.goto-pop [data-day=\"{browse['back35']}\"]').click(); }})()"""),
            ("until", f"""(() => {{ const d = document.querySelector('.day-list .day[data-day="{browse['back35']}"]');
               return d && !document.querySelector('.goto-pop') ? {{day: __browse.s.day,
                 selected: d.getAttribute('aria-selected'), focus: document.activeElement === d, hash: location.hash,
                 none: [...document.querySelectorAll('.gp-day')].length}} : null; }})()"""),
        ]))
        assert got["day"] == browse["back35"] and got["selected"] == "true" and got["focus"] is True
        assert f"day={browse['back35']}" in got["hash"]

    def test_go_to_date_shades_days_by_runs_and_mutes_empty_ones(self, browse, chrome):
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse, day=browse["today"])), ("until", PANE),
            ("run", "document.querySelector('.goto').click()"),
            ("until", """(() => { const p = document.querySelector('.goto-pop'); if (!p) return null;
               const t = p.querySelector('.gp-day.today'); return {today: t && [t.disabled, t.classList.contains('chosen'), t.title, t.style.background],
                 off: [...p.querySelectorAll('.gp-day:disabled')].every(b => !b.style.background), focus: document.activeElement === t}; })()"""),
        ]))
        assert got["today"] == [False, True, f"{browse['today']} · 8 runs", "rgb(201, 201, 195)"]   # the month's busiest day
        assert got["off"] is True and got["focus"] is True

    def test_keyboard_days_tracks_and_root_menu(self, browse, chrome, days):
        key = lambda k: f"document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {{key: '{k}', bubbles: true}}))"   # noqa: E731
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse, day=browse["today"])), ("until", PANE),
            ("run", "document.querySelector('.day-list .day').focus()"),
            ("run", key("ArrowDown")), ("run", "window.__k = [document.activeElement.dataset.fid, __browse.s.day]"),
            ("run", key("Enter")), ("run", "window.__k.push(__browse.s.day)"),
            ("run", key("ArrowRight")), ("run", key("ArrowLeft")), ("run", "window.__k.push(document.activeElement.dataset.fid)"),
            ("run", "document.querySelector('.tseg[data-fid=\"status:all\"]').focus()"),
            ("run", key("ArrowRight")), ("run", "window.__k.push(__browse.s.status, document.activeElement.dataset.fid)"),
            ("run", key("End")), ("run", "window.__k.push(__browse.s.status)"),
            ("run", "document.querySelector('.root-card').focus()"), ("run", key("ArrowDown")),
            ("run", "window.__k.push(document.activeElement.getAttribute('aria-checked'), !document.querySelector('.root-pop').hidden)"),
            ("run", key("ArrowDown")), ("run", key("Enter")),
            ("until", f"__browse.root === '{browse['other']}' ? window.__k.concat([document.querySelector('.root-pop').hidden]) : null"),
        ]))
        today, before = browse["today"], days[1]
        assert got == [f"day:{before}", today, before, f"day:{before}",
                       "completed", "status:completed", "error", "true", True, True]

    def test_root_menu_lists_roots_with_a_tick_and_adds_and_removes(self, browse, chrome):
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse)), ("until", PANE),
            ("run", "document.querySelector('.root-card').click()"),
            ("until", """(() => { const items = [...document.querySelectorAll('.rm-item')]; return items.length ? items.map(i =>
               [i.getAttribute('role'), i.getAttribute('aria-checked'), i.querySelector('.rm-name').textContent, !!i.querySelector('.rm-tick svg'), i.title]) : null; })()"""),
        ]))
        assert [g[:2] + g[3:4] for g in got] == [["menuitemradio", "true", True], ["menuitemradio", "false", False], ["menuitem", None, False]]
        assert got[0][2].endswith("/lab") and got[1][2].endswith("/other") and got[2][2] == "Add root…"
        assert got[0][4].endswith("/lab")                                          # the full path on hover
        opened = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse)), ("until", PANE),
            ("run", "document.querySelector('.root-card').click()"), ("run", "document.querySelector('.rm-add').click()"),
            ("until", "document.activeElement?.id === 'add-field' ? [document.querySelector('.rm-add').hidden, "
                      "!document.querySelector('.root-pop').hidden] : null"),
        ]))
        assert opened == [True, True]

    def test_one_selection_mark_a_tint_and_a_short_straight_bar(self, browse, chrome):
        today = browse["today"]
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse, day=today, fridge="b", sel=f"{today}/b/0001")), ("until", PANE),
            ("until", """(() => { const row = document.querySelector('.row-wrap.selected'); if (!row) return null;
              const mark = el => { const b = el.querySelector(':scope > .selbar'), cs = b && getComputedStyle(b), r = el.getBoundingClientRect(), q = b && b.getBoundingClientRect();
                return b ? {w: q.width, top: q.top - r.top, bottom: r.bottom - q.bottom, left: q.left - r.left, bg: cs.backgroundColor, radius: cs.borderRadius, display: cs.display} : null; };
              const fr = document.querySelector('.day.selected');
              return {fridge: mark(fr), frBg: getComputedStyle(fr).backgroundColor, row: mark(row),
                      ring: getComputedStyle(row.querySelector('.lrow')).boxShadow, rowBg: getComputedStyle(row.querySelector('.lrow')).backgroundColor,
                      selected: document.querySelectorAll('#left .selected').length}; })()"""),
        ]))
        bar = {"w": 3, "top": 9, "bottom": 9, "left": 0, "bg": "rgb(244, 81, 30)", "radius": "0px 2px 2px 0px", "display": "block"}
        assert got["fridge"] == bar and got["row"] == bar
        assert got["frBg"] == got["rowBg"] == "rgba(244, 81, 30, 0.08)" and got["ring"] == "none"
        assert got["selected"] == 1              # one thing selected in the left pane

    def test_the_list_is_one_card_with_hour_headings_as_rows_inside_it(self, browse, chrome):
        # polish-07 follow-up 1: no card per hour; headings are 34 px rows in one card, no gaps, and the pinned copy
        # is the same row over the card. The same for All days.
        layout = """(() => { const R = e => e.getBoundingClientRect(), card = document.querySelectorAll('.blk-panel');
          if (!card.length) return null;
          const c = R(card[0]), blks = [...document.querySelectorAll('.vspace .blk:not(.blk-panel)')].map(e => [e.className, R(e)]).sort((a, b) => a[1].top - b[1].top);
          return {cards: card.length, heads: blks.filter(b => b[0].includes('blk-section')).map(b => [Math.round(b[1].height), b[1].left === c.left && b[1].right === c.right]),
                  gaps: blks.slice(1).map((b, i) => Math.round(b[1].top - blks[i][1].bottom)).filter(g => g !== 0),
                  ends: [Math.round(blks[0][1].top - c.top), Math.round(c.bottom - blks.at(-1)[1].bottom)],
                  lastBeforeHead: blks.filter((b, i) => blks[i + 1]?.[0].includes('blk-section')).map(b => b[0].includes(' last')),
                  names: [...document.querySelectorAll('.vspace .sec-name')].map(e => e.textContent),
                  insets: [...new Set([...document.querySelectorAll('.vspace .sec-name')].map(e => Math.round(e.getBoundingClientRect().left - c.left)))]}; })()"""
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse, day=browse["today"])), ("until", PANE), ("until", layout),
            ("run", "window.__day = " + layout),
            ("run", "document.querySelector('.pane.center').style.height = '260px'"),
            ("run", """(() => { const h = [...document.querySelectorAll('.vspace .blk-section')].find(e => e.textContent.startsWith('14:00'));
                       const sc = document.querySelector('.center-scroll'); sc.scrollTop = parseFloat(h.style.transform.match(/[\\d.]+/)[0]) + 20; })()"""),
            ("until", """(() => { const pin = document.querySelector('.pin'), pi = pin.querySelector('.pin-in'), c = document.querySelector('.blk-panel').getBoundingClientRect();
                         if (pin.hidden) return null; const r = pi.getBoundingClientRect();
                         return {pin: pi.innerText.split('\\n')[0], h: Math.round(r.height), edges: r.left === c.left && r.right === c.right, bg: getComputedStyle(pi).backgroundColor}; })()"""),
            ("run", "window.__pin = " + """(() => { const pi = document.querySelector('.pin-in'), c = document.querySelector('.blk-panel').getBoundingClientRect(), r = pi.getBoundingClientRect();
                       return {pin: pi.innerText.split('\\n')[0], h: Math.round(r.height), edges: r.left === c.left && r.right === c.right,
                               bg: getComputedStyle(pi).backgroundColor === getComputedStyle(document.querySelector('.blk-panel')).backgroundColor}; })()"""),
            ("run", "document.querySelector('.center-scroll').scrollTop = 0"),       # the list keeps its place otherwise
            ("go", browse_url(browse, day="all")), ("until", PANE), ("until", f"document.querySelector('.ch-title h1').textContent === 'All days' ? {layout} : null"),
            ("until", "({day: window.__day, pin: window.__pin, all: " + layout + "})"),
        ]))
        day, pin, everything = got["day"], got["pin"], got["all"]
        assert day["cards"] == 1 and day["names"] == ["23:00", "14:00", "10:00", "09:00"]
        assert day["heads"] == [[41, True]] + [[34, True]] * 3 and day["gaps"] == [] and day["ends"] == [0, 0]
        assert day["lastBeforeHead"] == [True, True, True]          # no hairline under a group's last row
        assert day["insets"] == [14]                                  # every heading, the first too, on the rows' inset
        assert pin == {"pin": "14:00", "h": 34, "edges": True, "bg": True}
        assert everything["cards"] == 1 and everything["gaps"] == [] and everything["heads"][0] == [41, True] and all(h == [34, True] for h in everything["heads"][1:])
        assert len(everything["names"]) > 1

    def test_the_sort_menu_says_by_start_time_while_grouped_by_hour(self, browse, chrome):
        menu = "[...document.querySelectorAll('.sort-opt')].filter(o => !o.hidden).map(o => [o.querySelector('.sort-name').textContent, o.querySelector('.sort-hint').textContent])"
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse, day=browse["today"], sort="started")), ("until", PANE),
            ("until", f"document.querySelector('.vspace .sec-name') ? {{day: {menu}, key: document.querySelector('.sort-key').getAttribute('aria-label')}} : null"),
            ("run", f"window.__day = {{day: {menu}, key: document.querySelector('.sort-key').getAttribute('aria-label')}}"),
            ("go", browse_url(browse, day="all")), ("until", PANE),
            ("until", f"document.querySelector('.vspace .sec-name') ? {{grouped: window.__day, all: {menu}}} : null"),
        ]))
        # Start time is the same as Newest first there, so it is left out and a link with it shows Newest first.
        assert got["grouped"]["day"] == [["Newest first", "by start time"], ["Oldest first", "by start time"]]
        assert got["grouped"]["key"] == "Sort: Newest first, by start time"
        assert got["all"] == [["Newest first", "run ID"], ["Oldest first", "run ID"], ["Start time", "newest first"]]

    def test_go_to_date_fits_inside_the_left_pane(self, browse, chrome):
        got = asyncio.run(_flow(chrome, [
            ("go", browse_url(browse)), ("until", PANE),
            ("run", "document.querySelector('.goto').click()"),
            ("until", """(() => { const p = document.querySelector('.goto-pop'); if (!p) return null;
              const R = e => e.getBoundingClientRect(), pop = R(p), pane = R(document.querySelector('.pane.left')), card = R(document.querySelector('.root-card'));
              const cells = [...p.querySelectorAll('.gp-day')].map(c => R(c));
              return {inside: pop.left > pane.left && pop.right < pane.right, card: [pop.left === card.left, pop.right === card.right],
                      cells: cells.every(c => c.right <= pop.right && c.left >= pop.left), w: Math.round(pop.width)}; })()"""),
        ]))
        assert got["inside"] and got["card"] == [True, True] and got["cells"]


# ── Browse polish-08: one 40 px line per run, facts said once, the inspector's essentials and its Details fold ────

ROWS = """(() => { const rows = [...document.querySelectorAll('.vspace .blk-row')].sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
  return rows.length ? rows.map(b => { const r = b.querySelector('.lrow'), box = r.getBoundingClientRect(), q = s => r.querySelector(s)?.textContent ?? null;
    return {h: box.height, cols: [...r.children].map(e => [e.className.split(' ')[0], Math.round(e.getBoundingClientRect().width)]),
      id: q('.rno'), fridge: q('.rfr'), name: q('.rname'), reads: q('.rreads'), badge: q('.ibadge'), grid: q('.rgrid'), time: q('.rtime'), took: q('.rtook'), size: q('.rsize'), dot: q('.sdot'),
      right: [...r.querySelectorAll('.rtime, .rtook')].map(e => [getComputedStyle(e).textAlign, Math.round(box.right - e.getBoundingClientRect().right)])}; }) : null; })()"""
HEAD = "(h => h && h.offsetParent ? [h.textContent, document.querySelector('.ch-title .meta').textContent] : null)(document.querySelector('.ch-title h1'))"
INSP = "document.querySelector('.insp .essentials') && document.querySelector('.path')?.title"


def browse_page(b, chrome, until, *run, width=1440, **h):
    return asyncio.run(_flow(chrome, [("width", width), ("go", browse_url(b, **h)), ("until", PANE), *[("run", r) for r in run], ("until", until)]))


@pytest.fixture(scope="module")
def days(browse):
    from datetime import date, timedelta
    t = date.fromisoformat(browse["today"])
    return {k: (t - timedelta(days=k)).isoformat() for k in (0, 1, 35)}


class TestRunLine:
    def test_the_columns_of_a_run(self, browse, chrome, days):
        got = browse_page(browse, chrome, ROWS, day=days[0], fridge="b")
        assert [r["h"] for r in got] == [40, 40]
        assert [c for c, _ in got[0]["cols"]] == ["rstar", "rid", "well", "rmain", "rgrid", "rtime", "rtook"]
        assert [w for c, w in got[0]["cols"] if c != "rmain"] == [16, 44, 76, 160, 48, 44]
        late, err = got
        assert [late[k] for k in ("id", "name", "reads", "grid", "time", "took")] == ["0002", "scan", "sig", "x 5", "23:05", "30 s"]
        assert late["badge"] is None and err["badge"] == "error"                 # only a run that didn't complete says so
        for r in got:
            assert r["size"] is None and r["dot"] is None and r["fridge"] is None    # one fridge: the heading says it
            assert r["right"] == [["right", 72], ["right", 14]]

    def test_a_narrow_list_gives_up_the_grid_not_the_procedure(self, browse, chrome, days):
        # the narrowest three-pane window, where a mixed list has the least room
        for h in ({"day": days[0]}, {"day": days[0], "fridge": "b"}):
            got = browse_page(browse, chrome, """(n => n.length ? n.filter(e => e.scrollWidth > e.clientWidth).map(e => e.textContent) : null)([...document.querySelectorAll('.rname')])""", width=1210, **h)
            assert got == []

    def test_the_fridge_on_rows_only_where_one_heading_mixes_fridges(self, browse, chrome, days):
        got = browse_page(browse, chrome, ROWS, day=days[0])
        assert [(r["time"][:2], r["fridge"]) for r in got] == [("23", None), ("14", "b"), ("14", "a"), ("10", None), ("09", None)]
        assert len({r["cols"][1][1] for r in got}) == 1                          # the columns still line up
        heads = "document.querySelector('.vspace .blk-row') ? [...document.querySelectorAll('.vspace .sec-meta')].map(e => e.textContent) : null"
        assert browse_page(browse, chrome, heads, day=days[0]) == ["1 run · b", "3 runs", "2 runs · a", "2 runs · a"]     # else the hour says it
        got = browse_page(browse, chrome, ROWS, day=days[0], status="error")
        assert [r["fridge"] for r in got] == ["b"]                                # filtering doesn't move the columns
        assert {r["fridge"] for r in browse_page(browse, chrome, ROWS, day="all")} == {None}     # sections per day and fridge
        for h in ({"day": days[0]}, {"day": "all"}):
            assert {r["fridge"] for r in browse_page(browse, chrome, ROWS, fridge="b", **h)} == {None}

    def test_a_fold_keeps_its_range_count_and_times(self, browse, chrome, days):
        got = browse_page(browse, chrome, ROWS, day=days[0], fridge="a")
        fold = got[-1]
        assert [fold[k] for k in ("id", "name", "badge", "time")] == ["0001–0002", "rep", "× 2", "09:58–09:59"]
        assert fold["h"] == 40 and fold["right"] == [["right", 14]]

    def test_a_long_name_is_cut_before_its_badge(self, browse, chrome, days):
        long = "document.querySelectorAll('.rname').forEach(e => { e.textContent = 'a_procedure_with_a_very_long_name_'.repeat(3); })"
        got = browse_page(browse, chrome, """(() => { const m = [...document.querySelectorAll('.rmain')].find(e => e.querySelector('.ibadge')), n = m.querySelector('.rname'), b = m.querySelector('.ibadge');
          return {cut: n.scrollWidth > n.clientWidth && getComputedStyle(n).textOverflow, whole: b.scrollWidth <= b.clientWidth, h: b.offsetHeight < 20,
                  inside: b.getBoundingClientRect().right <= m.getBoundingClientRect().right + .5}; })()""", long, day=days[0], fridge="b")
        assert got == {"cut": "ellipsis", "whole": True, "h": True, "inside": True}

    def test_the_star_shows_when_starred_and_on_hover_only(self, browse, chrome, days):
        path = f"{days[1]}/a/0001"
        look = "(s => s && [s.getAttribute('aria-pressed'), +getComputedStyle(s).opacity, Math.round(s.getBoundingClientRect().left + 14 - s.closest('.row-wrap').getBoundingClientRect().left)])(document.querySelector('.row-wrap .star'))"
        assert browse_page(browse, chrome, look, day=days[1]) == ["false", 0, 22]
        try:
            starred = f"(v => v && v[1] === 1 ? v : null)({look})"
            assert browse_page(browse, chrome, starred, f"__browse.toggleStar('{path}', true)", day=days[1]) == ["true", 1, 22]
        finally:
            browse_page(browse, chrome, "__browse.starred.size ? null : true", f"__browse.toggleStar('{path}', false)", day=days[1])

    def test_durations_fit_their_column(self, server, chrome):
        run = "import('/assets/js/format.js').then(m => { window.__t = JSON.stringify([0.2, 9.94, 59.4, 59.6, 754, 3569, 3575, 45780, 360000, null].map(m.took).concat([1e-6, 1.5e-7, 2.345e5, 1e5].map(m.num))); })"
        got = asyncio.run(_flow(chrome, [("go", f"{server['base']}/assets/index.html"), ("run", run), ("until", "window.__t ? JSON.parse(window.__t) : null")]))
        assert got[:10] == ["0.2 s", "9.9 s", "59 s", "1 min", "13 min", "59 min", "1.0 h", "12.7 h", "100 h", "—"]
        assert all(len(t) <= 6 for t in got[:10]) and got[10:] == ["1e-6", "1.5e-7", "2.35e5", "1e5"]


class TestHeadings:
    def test_the_list_heading(self, browse, chrome, days):
        assert browse_page(browse, chrome, HEAD, day=days[1]) == ["Yesterday", "1 run · a"]
        assert browse_page(browse, chrome, HEAD, day=days[35]) == [days[35], "1 run · a"]
        assert browse_page(browse, chrome, HEAD, day=days[0]) == ["Today", "8 runs"]
        assert browse_page(browse, chrome, HEAD, day=days[0], fridge="b") == ["Today", "2 runs · b"]
        assert browse_page(browse, chrome, HEAD, day="all") == ["All days", "48 runs"]
        assert browse_page(browse, chrome, HEAD, day="all", fridge="b") == ["All days", "2 runs · b"]
        assert browse_page(browse, chrome, HEAD, day=days[1], fridge="b") == ["Yesterday", "0 runs · b"]
        crumbs = browse_page(browse, chrome, "document.querySelector('#crumbs').innerText || null", day=days[1])
        assert crumbs.split() == ["Data", "/", days[1], "/", "all", "fridges"]      # the date is kept there

    def test_hour_headings_only_with_more_than_one_hour(self, browse, chrome, days):
        names = "document.querySelector('.vspace .blk-row') ? {names: [...document.querySelectorAll('.vspace .sec-name')].map(e => e.textContent), first: document.querySelector('.blk-row').classList.contains('first'), pin: document.querySelector('.pin').hidden} : null"
        assert browse_page(browse, chrome, names, day=days[1]) == {"names": [], "first": True, "pin": True}
        assert browse_page(browse, chrome, names, day=days[0], fridge="b")["names"] == ["23:00", "14:00"]
        assert browse_page(browse, chrome, names, day=days[0], status="error")["names"] == []

    def test_the_first_heading_has_the_others_space_above_it(self, browse, chrome, days):
        for h in ({"day": days[0]}, {"day": "all"}):
            got = browse_page(browse, chrome, """(() => { const R = e => e.getBoundingClientRect(), heads = [...document.querySelectorAll('.vspace .sec-name')].map(R).sort((a, b) => a.top - b.top);
              const thumbs = [...document.querySelectorAll('.vspace .well.mini')].map(R); if (heads.length < 2 || !thumbs.length) return null;
              return [heads[0].top - R(document.querySelector('.blk-panel')).top, heads[1].top - Math.max(...thumbs.map(t => t.bottom).filter(b => b < heads[1].top))]; })()""", **h)
            assert got[0] == pytest.approx(got[1], abs=0.6)


class TestLeftPaneSaysLess:
    def test_the_status_track_names_its_first_dot(self, browse, chrome, days):
        got = browse_page(browse, chrome, "[...document.querySelectorAll('.tseg[data-act=status]')].map(b => [b.innerText.replace(/\\s+/g, ' ').trim(), b.getAttribute('aria-label'), b.title])", day=days[0])
        assert got == [["All", "All statuses, 8 runs", ""], ["Done 6", "Done 6", "Completed 6"], ["1", "Stopped 1", "Stopped 1"], ["1", "Error 1", "Error 1"]]

    def test_busy_counts_fit_the_status_track(self, browse, chrome, days):
        got = browse_page(browse, chrome, "(t => ({fits: t.scrollWidth <= t.clientWidth, segs: [...t.children].every(b => b.scrollWidth <= b.clientWidth)}))(document.querySelectorAll('.track')[1])",
                          "document.querySelectorAll('.tseg[data-act=status] .count').forEach((c, i) => { c.textContent = ['3\u2009794', '211', '54'][i]; })")
        assert got == {"fits": True, "segs": True}

    def test_the_calendar_covers_the_chosen_row(self, browse, chrome, days):
        got = browse_page(browse, chrome, """(() => { const p = document.querySelector('.goto-pop'); if (!p) return null;
          const R = e => e.getBoundingClientRect(), list = document.querySelector('.lp-days'), cut = R(list).top + parseFloat(getComputedStyle(list).clipPath.slice(6));
          return [cut >= R(p).top + parseFloat(getComputedStyle(p).borderRadius), cut < R(p).bottom]; })()""", "document.querySelector('.goto').click()")
        assert got == [True, True]
        assert browse_page(browse, chrome, "document.querySelector('.goto-pop') ? null : getComputedStyle(document.querySelector('.lp-days')).clipPath",
                           "document.querySelector('.goto').click()", "document.querySelector('.goto').click()") == "none"


class TestInspectorEssentials:
    def test_the_order_and_the_rows(self, browse, chrome, days):
        got = browse_page(browse, chrome, f"""{INSP} ? {{top: document.querySelector('.insp-title').innerText.replace(/\\s+/g, ' '),
          order: [...document.querySelector('.insp').children].map(e => e.className.split(' ')[0] || e.id),
          rows: [...document.querySelectorAll('.essentials .kv')].map(r => [r.querySelector('.k').textContent, r.querySelector('.v').innerText]),
          keys: [...document.querySelectorAll('.actions .key.icon')].map(k => [k.innerText.trim(), k.title, k.getAttribute('aria-label') === k.title, k.offsetWidth])}} : null""",
                          day=days[0], sel=f"{days[0]}/a/0006")
        assert got["top"] == "0006 line sweep · stopped"
        assert got["order"] == ["insp-head", "well", "actions", "kvs", "details-key", "kvs"]
        assert got["rows"] == [["axis 0", "x 0 … 1 V · 5"], ["readout", "sig · mV"], ["started · took", "14:20:00 · 30 s"]]      # no sample or operator here
        assert [k[1] for k in got["keys"]][:3] == ["Star run", "Copy path", "Copy Python to open this run"]
        assert all(k[0] == "" and k[2] and k[3] == 36 for k in got["keys"])       # icons only: the name is on hover

    def test_details_are_closed_until_opened_and_stay_so(self, browse, chrome, days):
        fold = "[document.querySelector('.details-key').getAttribute('aria-expanded'), document.querySelector('#insp-details').hidden]"
        ready = f"{INSP} ? {fold} : null"
        a, b = f"{days[0]}/a/0006", f"{days[0]}/b/0001"
        asyncio.run(_flow(chrome, [("go", browse_url(browse)), ("until", PANE), ("run", "localStorage.removeItem('orchid.details')"), ("until", "true")]))
        try:
            assert browse_page(browse, chrome, ready, day=days[0], sel=a) == ["false", True]
            opened = asyncio.run(_flow(chrome, [("go", browse_url(browse, day=days[0], sel=a)), ("until", f"{INSP} ? true : null"),
                                                ("run", "document.querySelector('.details-key').click()"), ("run", f"__browse.select('{b}')"),
                                                ("until", f"{INSP}?.endsWith('b/0001') ? {fold} : null")]))
            assert opened == ["true", False]                                     # another run
            assert browse_page(browse, chrome, ready, day=days[0], sel=a) == ["true", False]        # another visit
        finally:
            asyncio.run(_flow(chrome, [("go", browse_url(browse)), ("until", PANE), ("run", "localStorage.removeItem('orchid.details')"), ("until", "true")]))

    def test_the_path_is_one_line_and_copies_whole(self, browse, chrome, days):
        got = browse_page(browse, chrome, f"""{INSP} && window.__copied !== undefined ? (p => ({{text: p.textContent.replace(/\u00a0/g, ' '), full: p.title, copied: window.__copied,
          line: p.offsetHeight < 24, fits: p.querySelector('.p-end').getBoundingClientRect().right <= p.getBoundingClientRect().right + .5}}))(document.querySelector('.path')) : null""",
                          f"""new Promise(done => {{ const go = () => {{ if (!({INSP})) return setTimeout(go, 30);
            document.querySelector('.details-key').click(); const p = document.querySelector('.path'); getSelection().selectAllChildren(p);
            const e = new ClipboardEvent('copy', {{bubbles: true, cancelable: true, clipboardData: new DataTransfer()}}); p.dispatchEvent(e);
            window.__copied = e.clipboardData.getData('text/plain'); localStorage.removeItem('orchid.details'); done(); }}; go(); }})""", day=days[0], sel=f"{days[0]}/a/0006")
        assert got["text"].endswith("/lab › …/a/0006") and got["line"] and got["fits"]
        assert got["full"].endswith(f"/lab/{days[0]}/a/0006") and got["copied"] == got["full"]


# ── Browse polish-09: the fridge as scope, flat days, the Hours bar ───────────────────────────────────────────────

NAMES = ["bluefors-LD400-2 · main lab", "bluefors-XLD1000 · basement", "blueforce test cryostat", "iceox", "bluefors", "adr", "cryo-probe",
         "kelvinox", "leiden", "triton", "a dilution unit with a name that is much longer than any menu should be"]


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    """``open()`` serves two roots with a person's folder of their own. `lab`: 12-18 on `a` (one run in each hour 0–19),
    `b` 12-18 09:30 ×2, 12-05 on `b` ×2 and `c` ×1, 12-20 on `c` (the newest), a run of no day-and-fridge folder none.
    `many`: 11 fridges, one run each, the first the newest."""
    from werkzeug.serving import make_server
    tmp, servers = tmp_path_factory.mktemp("lab"), []
    for h in range(20):
        _run(tmp / "lab", f"2026-12-18/a/{h + 1:04d}", f"p{h}", f"2026-12-18T{h:02d}:10:00-06:00", "error" if h == 3 else "completed")
    for rel, at in [("2026-12-18/b/0001", "18T09:30"), ("2026-12-18/b/0002", "18T09:40"), ("2026-12-05/b/0001", "05T10:00"),
                    ("2026-12-05/b/0002", "05T10:30"), ("2026-12-05/c/0001", "05T10:40"), ("2026-12-20/c/0001", "20T08:00")]:
        _run(tmp / "lab", rel, "q" + rel[-1], f"2026-12-{at}:00-06:00")
    for k, name in enumerate(NAMES):
        _run(tmp / "many", f"2026-12-18/{name}/0001", "p", f"2026-12-18T{20 - k:02d}:00:00-06:00")

    def start(home=None):
        home = home or tmp_path_factory.mktemp("home")
        srv = make_server("127.0.0.1", 0, create_app([tmp / "lab", tmp / "many"], store=Store(home), workers=0), threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        base = f"http://127.0.0.1:{srv.server_port}"
        ids = [r["id"] for r in json.load(urllib.request.urlopen(f"{base}/api/roots"))]
        return {"base": base, "rid": ids[0], "many": ids[1], "home": home}
    yield start
    for srv in servers:
        srv.shutdown()


@pytest.fixture(scope="module")
def shared(lab):
    return lab()


def key(k):
    return f"document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {{key: '{k}', bubbles: true, cancelable: true}}))"


def in_many(b):
    return {**b, "rid": b["many"]}


OPTS = "[...document.querySelectorAll('.fp-opt')].map(o => [o.querySelector('.fc-name').textContent, o.querySelector('.count').textContent, o.getAttribute('aria-selected') === 'true' && !!o.querySelector('.rm-tick svg')])"
CARD = "(c => [c.querySelector('.fc-name').textContent, c.querySelector('.fc-count').textContent.replace('\u2009', ' ')])(document.querySelector('.fridge-card'))"
DAYS = "[...document.querySelectorAll('.day')].map(d => [d.dataset.day, +d.querySelector('.count').textContent])"
OPEN = "document.querySelector('.fridge-card').click()"
NONE = "(n => n && [...n.querySelectorAll('p, .key')].map(e => e.innerText.trim()))(document.querySelector('.none'))"


class TestFridgeCard:
    def test_the_card_and_its_menu(self, shared, chrome):
        got = browse_page(shared, chrome, f"""(() => {{ const c = document.querySelector('.fridge-card'), p = document.querySelector('.fridge-pop'); if (!p) return null;
          const R = e => e.getBoundingClientRect(), root = R(document.querySelector('.root-card')), cs = getComputedStyle(c);
          return {{card: {CARD}, h: c.offsetHeight, gap: R(c).top - root.bottom, radius: cs.borderRadius, bg: cs.backgroundColor, ring: cs.boxShadow, role: [c.getAttribute('role'), c.getAttribute('aria-haspopup'), c.getAttribute('aria-expanded')],
                   icon: getComputedStyle(c.querySelector('.fr-ic')).color, opts: {OPTS}, under: R(p).top - R(c).bottom, field: !!p.querySelector('input'), line: p.querySelector('.fp-list').children[1].className}}; }})()""",
                          OPEN, day="2026-12-18", fridge="b")
        assert got["card"] == ["b", "4 runs"] and got["h"] == 36 and got["gap"] == 6 and got["radius"] == "9px" and got["bg"] == "rgb(241, 241, 238)"
        assert got["role"] == ["button", "listbox", "true"] and "rgb(244, 81, 30)" in got["ring"] and got["under"] == 6
        assert got["opts"] == [["All fridges", "26", False], ["c", "2", False], ["a", "20", False], ["b", "4", True]]       # by newest run
        assert got["line"] == "fp-line" and got["field"] is False                 # no filter field for 3 fridges

    def test_all_fridges_shows_two_dots(self, shared, chrome):
        got = browse_page(shared, chrome, f"[...{CARD}, document.querySelectorAll('.fridge-card .fr-dots i').length, !!document.querySelector('.fridge-card svg.fr')]", day="2026-12-18")
        assert got == ["All fridges", "26 runs", 2, False]

    def test_keys_open_move_choose_and_close(self, shared, chrome):
        focus = "document.querySelector('.fridge-card').focus()"
        at = "window.__k.push(document.querySelector('.fp-opt.at .fc-name').textContent)"
        got = browse_page(shared, chrome, "window.__k.length === 7 ? window.__k : null", "window.__k = []", focus, key("Enter"), at, key("ArrowDown"), at, key("ArrowUp"), key("ArrowUp"), at,
                          key("b"), at, key("Escape"), "window.__k.push(document.activeElement.className + !!document.querySelector('.fridge-pop'))",
                          key(" "), key("ArrowDown"), key("Enter"), "window.__k.push(__browse.s.fridge, document.activeElement.classList.contains('fridge-card'))",
                          day="2026-12-18", fridge="c")
        assert got == ["c", "a", "All fridges", "b", "fridge-cardfalse", "a", True]

    def test_the_breadcrumb_opens_the_menu(self, shared, chrome):
        got = browse_page(shared, chrome, "document.querySelector('.fridge-pop') ? document.querySelector('#crumbs').innerText.split(/\\s+/) : null",
                          "document.querySelector('.crumb-fridge').click()", day="2026-12-18", fridge="b")
        assert got == ["Data", "/", "2026-12-18", "/", "b"]

    def test_many_fridges_get_a_filter_field(self, shared, chrome):
        typed = "(i => { i.value = '%s'; i.dispatchEvent(new Event('input', {bubbles: true})); })(document.querySelector('.fp-input'))"
        match = "(m => m.hidden ? null : m.textContent)(document.querySelector('.fp-match'))"
        got = browse_page(in_many(shared), chrome, "window.__k.length === 5 ? window.__k : null", OPEN,
                          f"window.__k = [[document.activeElement.className, document.querySelectorAll('.fp-opt').length, {match}, document.querySelector('.fridge-pop').offsetWidth]]",
                          typed % "BLUEF", f"window.__k.push([{OPTS}.map(o => o[0]), {match}, document.querySelector('.fridge-pop').offsetWidth])",
                          typed % "nothing", f"window.__k.push([{OPTS}.map(o => o[0]), {match}])",
                          typed % "probe", f"window.__k.push({match})", key("Enter"), "window.__k.push(__browse.s.fridge)", day="2026-12-18", fridge="iceox")
        assert got[0] == ["fp-input", 12, None, 360]
        assert got[1] == [["All fridges", NAMES[0], NAMES[1], NAMES[2], "bluefors"], "4 of 11 fridges match", 360]
        assert got[2] == [["All fridges"], "0 of 11 fridges match"] and got[3:] == ["1 of 11 fridges match", "cryo-probe"]

    def test_long_names_are_cut_with_the_whole_name_on_hover(self, shared, chrome):
        cut = "(n => n.scrollWidth > n.clientWidth && getComputedStyle(n).textOverflow)"
        got = browse_page(in_many(shared), chrome, f"""document.querySelector('.fridge-pop') ? [{cut}(document.querySelector('.fridge-card .fc-name')), document.querySelector('.fridge-card').title,
          [...document.querySelectorAll('.fp-opt')].filter(o => {cut}(o.querySelector('.fc-name'))).map(o => o.title)] : null""", OPEN, day="2026-12-18", fridge=NAMES[0])
        assert got == ["ellipsis", NAMES[0], [NAMES[-1]]]                          # whole in the menu, up to 360 px


class TestFridgeScope:
    LOOK = f"""(() => ({{card: {CARD}, days: {DAYS}, places: [...document.querySelectorAll('.place .count')].map(e => +e.textContent), head: {HEAD},
      secs: [...document.querySelectorAll('.vspace .sec-head')].map(e => [...e.children].map(c => c.textContent).join(' ')), type: [...document.querySelectorAll('.tseg[data-act=type] .count')].map(e => +e.textContent),
      status: [...document.querySelectorAll('.tseg[data-act=status] .count')].map(e => +e.textContent)}}))()"""

    def test_days_places_and_tracks_follow_the_fridge(self, lab, chrome):
        b = lab()
        for p in ("2026-12-18/a/0001", "2026-12-18/b/0001", "2026-12-05/b/0002", "2026-12-18/b/0099"):          # the last isn't there
            urllib.request.urlopen(urllib.request.Request(f"{b['base']}/api/stars", json.dumps({"root": b["rid"], "path": p, "on": True}).encode(), {"Content-Type": "application/json"}))
        got = browse_page(b, chrome, self.LOOK, day="starred", fridge="b")
        assert got["days"] == [["2026-12-18", 2], ["2026-12-05", 2]] and got["places"] == [3, 4] and got["type"] == [2, 2, 0]
        assert got["head"] == ["Starred", "2 runs · b"] and got["secs"] == ["2026-12-18 1 run", "2026-12-05 1 run", "missing 1 starred run not found"]
        got = browse_page(b, chrome, self.LOOK, day="all", fridge="b")
        assert got["secs"] == ["2026-12-18 2 runs", "2026-12-05 2 runs"] and got["head"] == ["All days", "4 runs · b"]
        got = browse_page(b, chrome, self.LOOK, day="all")
        assert got["days"] == [["2026-12-20", 1], ["2026-12-18", 22], ["2026-12-05", 3]] and got["places"] == [4, 26]
        assert got["secs"][:2] == ["2026-12-20 · c 1 run", "2026-12-18 · a 20 runs"] and got["head"] == ["All days", "26 runs"]
        got = browse_page(b, chrome, self.LOOK, day="2026-12-18", fridge="a")
        assert got["type"] == [20, 20, 0] and got["status"] == [19, 0, 1]

    def test_go_to_date_shades_the_fridges_days_only(self, shared, chrome):
        got = browse_page(shared, chrome, """(() => { const d = n => document.querySelector(`.gp-day[data-day="2026-12-${n}"]`); return d('05') && ['05', '18', '20', '21'].map(n =>
          [d(n).disabled, !!d(n).style.background, d(n).title]); })()""", "document.querySelector('.goto').click()", day="2026-12-18", fridge="a")
        assert got == [[False, False, "2026-12-05 · no a runs, 3 on other fridges"], [False, True, "2026-12-18 · 20 runs"],
                       [False, False, "2026-12-20 · no a runs, 1 on other fridges"], [True, False, "2026-12-21 · no runs"]]

    def test_changing_the_fridge_keeps_the_day_when_it_can(self, shared, chrome):
        look = "[__browse.s.day, __browse.s.fridge, __browse.s.sel]"
        go = lambda f, **h: browse_page(shared, chrome, look, f"__browse.setFridge({json.dumps(f)})", **h)      # noqa: E731
        assert go("a", day="2026-12-18", fridge="b", sel="2026-12-18/b/0001") == ["2026-12-18", "a", None]
        assert go(None, day="2026-12-18", fridge="b", sel="2026-12-18/b/0001") == ["2026-12-18", None, "2026-12-18/b/0001"]
        assert go("a", day="2026-12-05", fridge="b") == ["2026-12-18", "a", None]            # none that day: its newest day
        assert go("a", day="starred", fridge="b") == ["starred", "a", None]


class TestFridgeRemembered:
    def test_first_visit_then_kept_per_root_and_in_the_url(self, lab, chrome):
        b = lab()
        here = "__browse.index.state === 'ok' ? [__browse.s.fridge, __browse.s.day, new URLSearchParams(location.hash.slice(1)).get('fridge')] : null"
        saved = lambda: {Path(k).name: v.get("chosen", "?") for k, v in json.loads((b["home"] / "fridges.json").read_text())["roots"].items()}      # noqa: E731

        def wait(want):
            end = time.monotonic() + 5
            while saved() != want and time.monotonic() < end:
                time.sleep(.05)
            assert saved() == want
        assert browse_page(b, chrome, here) == ["c", "2026-12-20", "c"]              # the fridge with the newest run
        wait({"lab": "c"})
        assert browse_page(b, chrome, here, "__browse.setFridge('b')") == ["b", "2026-12-18", "b"]
        wait({"lab": "b"})
        assert browse_page(b, chrome, here) == ["b", "2026-12-18", "b"]              # another visit
        assert browse_page(b, chrome, here, day="2026-12-18", fridge="a")[0] == "a"    # a link shows what it names …
        assert browse_page(b, chrome, here, day="2026-12-18") == [None, "2026-12-18", None]
        assert saved() == {"lab": "b"}                                              # … and changes nothing kept
        assert browse_page(in_many(b), chrome, here)[0] == NAMES[0]                  # its own choice for each root
        browse_page(b, chrome, here, "__browse.setFridge(null)", day="2026-12-18", fridge="b")
        wait({"lab": None, "many": NAMES[0]})
        assert browse_page(lab(b["home"]), chrome, here) == [None, "2026-12-20", None]      # All fridges, after a restart too


class TestFlatDays:
    def test_a_day_is_one_row_and_a_click_chooses_it(self, shared, chrome):
        got = browse_page(shared, chrome, """[document.querySelector('.day-list').getAttribute('role'), [...document.querySelectorAll('.day')].map(d => [d.getAttribute('role'), d.offsetHeight, d.children.length]),
          document.querySelector('.day.selected').dataset.day, __browse.s.day, __browse.s.fridge]""", *["document.querySelectorAll('.day')[1].click()"] * 2, day="2026-12-18", fridge="b")
        assert got == ["listbox", [["option", 34, 4]] * 2, "2026-12-05", "2026-12-05", "b"]


class TestNoRunsOnTheFridge:
    def test_the_card_offers_the_fridge_with_the_most_runs(self, shared, chrome):
        assert browse_page(shared, chrome, HEAD, day="2026-12-05", fridge="a") == ["2026-12-05", "0 runs · a"]
        got = browse_page(shared, chrome, NONE, day="2026-12-05", fridge="a")
        assert got == ["No a runs on 2026-12-05", "This day has 3 runs on other fridges.", "Show 2 on b", "or All fridges"]
        assert browse_page(shared, chrome, NONE, day="2026-12-20", fridge="a")[1:] == ["This day has 1 run on another fridge.", "Show 1 on c"]
        after = "document.querySelector('.none') ? null : [__browse.s.day, __browse.s.fridge]"
        assert browse_page(shared, chrome, after, "document.querySelector('.none .key').click()", day="2026-12-05", fridge="a") == ["2026-12-05", "b"]
        assert browse_page(shared, chrome, after, "document.querySelector('.none .link').click()", day="2026-12-05", fridge="a") == ["2026-12-05", None]

    def test_a_day_without_any_runs(self, shared, chrome):
        assert browse_page(shared, chrome, NONE, day="2026-12-06", fridge="a") == ["No runs on 2026-12-06"]
        assert browse_page(shared, chrome, NONE, day="2026-12-06") == ["No runs on 2026-12-06"]

    def test_go_to_date_can_land_there(self, shared, chrome):
        got = browse_page(shared, chrome, NONE, "document.querySelector('.goto').click()", "document.querySelector('.gp-day[data-day=\"2026-12-20\"]').click()", day="2026-12-18", fridge="a")
        assert got[0] == "No a runs on 2026-12-20"

    def test_nothing_starred_on_the_fridge_isnt_a_filter(self, shared, chrome):
        assert browse_page(shared, chrome, NONE, day="starred", fridge="a") == ["No starred a runs"]


class TestHoursBar:
    KEYS = "(h => h.hidden ? [] : [...h.querySelectorAll('.hkey')].map(k => [k.innerText.trim().split(/\\s+/).join(' '), k.title]))(document.querySelector('.hours'))"
    ON = "[...document.querySelectorAll('.hkey')].filter(k => k.getAttribute('aria-selected') === 'true' && k.classList.contains('on')).map(k => +k.dataset.hour)"
    HOUR = "(s => document.querySelector('.pin').hidden ? null : document.querySelector('.pin .sec-name').textContent)()"

    def test_one_key_per_hour_in_the_lists_order(self, shared, browse, chrome, days):
        ready = f"document.querySelector('.vspace .blk-row') ? {self.KEYS} : null"
        got = browse_page(browse, chrome, ready, day=days[0])
        assert got == [["23 1", "23:00–00:00 · 1 run"], ["14 3", "14:00–15:00 · 3 runs"], ["10 2", "10:00–11:00 · 2 runs"], ["09 2", "09:00–10:00 · 2 runs"]]
        assert [k[0] for k in browse_page(browse, chrome, ready, day=days[0], sort="oldest")] == ["09 2", "10 2", "14 3", "23 1"]
        assert [k[0] for k in browse_page(browse, chrome, ready, day=days[0], fridge="b")] == ["23 1", "14 1"]
        for h in ({"day": days[1]}, {"day": "all"}, {"day": days[0], "status": "error"}):       # one hour, or not by hour
            assert browse_page(browse, chrome, ready, **h) == []
        look = browse_page(browse, chrome, "(k => k && [k.offsetHeight, getComputedStyle(k.children[0]).fontSize, getComputedStyle(k.children[1]).fontSize, getComputedStyle(k.children[1]).color])(document.querySelector('.hkey'))", day=days[0])
        assert look == [26, "12px", "10.5px", "rgb(154, 154, 149)"]

    def test_a_click_scrolls_and_the_raised_key_follows(self, shared, chrome):
        top = "Math.round([...document.querySelectorAll('.vspace .sec-name')].find(e => e.textContent === '12:00').closest('.blk').getBoundingClientRect().top - document.querySelector('.center-scroll').getBoundingClientRect().top)"
        frame = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
        got = browse_page(shared, chrome, "window.__k.length === 5 ? window.__k : null", f"window.__k = [{self.ON}]", "document.querySelector('.hkey[data-hour=\"12\"]').click()", frame,
                          f"window.__k.push([{self.ON}, {top}, document.querySelector('.pin .sec-name').textContent])",
                          "document.querySelector('.center-scroll').scrollTop += 74 * 3", frame, f"window.__k.push([{self.ON}, document.querySelector('.pin .sec-name').textContent])",
                          "document.querySelector('.hkey[data-hour=\"0\"]').click()", frame, f"window.__k.push({self.ON})",       # the list ends before 00:00 gets to the top
                          "document.querySelector('.center-scroll').scrollTop = 0", frame, f"window.__k.push({self.ON})", day="2026-12-18", fridge="a")
        assert got == [[19], [[12], 0, "12:00"], [[9], "09:00"], [0], [19]]

    def test_overflow_scrolls_sideways_and_keeps_the_raised_key_in_view(self, shared, chrome):
        inside = "(() => { const t = document.querySelector('.hours .track'), k = t.querySelector('.on').getBoundingClientRect(), r = t.getBoundingClientRect(); return [k.left >= r.left && k.right <= r.right, t.scrollLeft > 0]; })()"
        got = browse_page(shared, chrome, "window.__k || null", "document.querySelector('.hkey[data-hour=\"0\"]').click()", "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))",
                          f"(() => {{ const t = document.querySelector('.hours .track'); window.__k = [t.scrollWidth > t.clientWidth, t.offsetHeight, getComputedStyle(t).scrollbarWidth, ...{inside}, document.querySelector('.pane.center').scrollWidth <= document.querySelector('.pane.center').clientWidth]; }})()",
                          day="2026-12-18", fridge="a", width=1240)
        assert got == [True, 32, "none", True, True, True]

    def test_keys(self, shared, chrome):
        got = browse_page(shared, chrome, "window.__k || null", "document.querySelector('.hkey.on').focus()", key("ArrowRight"), key("ArrowRight"), key("ArrowLeft"),
                          f"window.__k = [document.activeElement.dataset.hour, {self.ON}, document.querySelector('.hours .track').getAttribute('role')]", day="2026-12-18", fridge="a")
        assert got == ["18", [19], "tablist"]                                       # ← and → move; Enter presses the key


# ── run folders named ID + text, and long procedure names ─────────────────────────────────────────────────────────

LONG = "He_Isw_ramp_with_a_procedure_name_that_goes_on_much_longer_than_any_row_or_pane_can_show_it"


@pytest.fixture(scope="module")
def named(tmp_path_factory):
    """12-18 on `a`: 0001_first and 0002_second, one series; 0003_He_Isw_ramp with a long name and an error; `notes`,
    a folder without a number."""
    from werkzeug.serving import make_server
    tmp = tmp_path_factory.mktemp("named")
    for rel, name, hm, status in [("0001_first", "rep", "10:00", "completed"), ("0002_second", "rep", "10:05", "completed"),
                                  ("0003_He_Isw_ramp", LONG, "10:10", "error"), ("notes", "n", "10:15", "completed")]:
        _run(tmp / "lab", f"2026-12-18/a/{rel}", name, f"2026-12-18T{hm}:00-06:00", status)
    srv = make_server("127.0.0.1", 0, create_app([tmp / "lab"], store=Store(tmp / "home"), workers=0), threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    yield {"base": base, "rid": json.load(urllib.request.urlopen(f"{base}/api/roots"))[0]["id"]}
    srv.shutdown()


class TestIdPlusTextFolders:
    SEL = "2026-12-18/a/0003_He_Isw_ramp"

    def test_the_list_shows_only_the_number(self, named, chrome):
        got = browse_page(named, chrome, """(() => { const n = [...document.querySelectorAll('.vspace .rno')]; return n.length && [n.map(e => e.textContent).sort(), n.find(e => e.textContent === '0003').title,
          [...document.querySelectorAll('.vspace .lrow')].filter(e => (e.getAttribute('aria-label') || '').startsWith('Run 0003 ')).length]; })()""", day="2026-12-18", fridge="a")
        assert got == [["0001–0002", "0003", "notes"], "0003_He_Isw_ramp", 1]

    @pytest.mark.parametrize("width", [1440, 1220])
    def test_a_long_name_is_cut_and_moves_nothing(self, named, chrome, width):
        got = browse_page(named, chrome, f"""(() => {{ const row = document.querySelector('.row-wrap.selected'), p = document.querySelector('.insp .pname'); if (!row || !p) return null;
          const R = e => e.getBoundingClientRect(), n = row.querySelector('.rname'), b = row.querySelector('.ibadge'), m = row.querySelector('.rmain'), pane = document.querySelector('.pane.right');
          const cut = e => e.scrollWidth > e.clientWidth && getComputedStyle(e).textOverflow, times = [...document.querySelectorAll('.vspace .rtime:not(.rspan)')].map(e => Math.round(R(e).left));
          return {{row: cut(n), tip: m.title.startsWith({json.dumps(LONG)}), badge: R(b).right <= R(m).right + .5, times: new Set(times).size,
                   big: document.querySelector('.insp .big').textContent, insp: cut(p), full: p.title, line: p.offsetHeight < 30, fits: R(p).right <= R(pane).right - 15}}; }})()""",
                          day="2026-12-18", fridge="a", sel=self.SEL, width=width)
        assert got == {"row": "ellipsis", "tip": True, "badge": True, "times": 1, "big": "0003", "insp": "ellipsis", "full": LONG, "line": True, "fits": True}

    def test_the_folder_is_still_the_whole_name(self, named, chrome):
        got = browse_page(named, chrome, "__browse.s.sel === __browse.runs.find(r => r.number === 3).path && new URLSearchParams(location.hash.slice(1)).get('sel')", day="2026-12-18", fridge="a", sel=self.SEL)
        assert got == self.SEL                                                  # links, stars and Copy use the folder
