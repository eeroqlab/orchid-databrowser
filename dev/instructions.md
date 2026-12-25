# Plan: log scales and there-and-back sweeps (`reverse=True`)

Written 2026-12-25, after the live viewer in orchid got both features. This file is the whole brief: it is meant for
a new Claude chat that works only in this repository. Nothing below is implemented yet. Function names and line
counts are from commit `9651306`; check them before relying on them.

## How to work here

- The user makes every commit and push. When a step is finished, give a one-line commit message.
- Change only this repository. orchid and zarro are separate repositories: read them for reference, and if something
  there must change, tell the user what and why instead of editing.
- One step at a time (the steps are below), each its own commit: code, tests, `docs/guide.md` (and
  `docs/data-format.md` where it applies), a numbered item in `CHANGES.txt`, then report and wait.
- Python: the conda env `orchid` (`~/miniconda3/envs/orchid/bin/python`), where this package, orchid and zarro are
  installed editable. Node isn't installed; check JavaScript in a browser.
- Try things on copies or generated runs, never on real run folders: opening a run writes `.orchid/` into it. Set
  `ORCHID_HOME` to a scratch folder when starting the app, so the user's stars and data roots are not touched. Stop
  any server you start.
- Tests: 250 pass today. Run them in three parts at the same time (about 15 s): `test_databrowser_page.py`,
  `test_databrowser_right_panel.py`, and the rest. The page tests need Chrome.
- This package must not import orchid (`tests/test_databrowser_independent.py`). Copy the small functions named below.

## What is wrong today

Checked on generated runs (see "Sample runs"):

| Case | Today |
|---|---|
| Heatmap with a `reverse=True` axis | **Wrong picture.** `edges()` in `map.js` compares the first and last coordinate, which are equal, so the axis covers −2.025 … −1.975 T instead of −2 … 2 and all 162 columns are squeezed into it. The same on y. |
| Map cursor, pins | `nearestIndex()` returns the first match, so only the way there can be reached. |
| Line or cut along such an axis | The loop is drawn correctly, in one colour. |
| Measurements on a loop | Misleading. For a hysteresis loop the "peak" is the turning point (2.0 T) with a meaningless FWHM. On the derivative only the forward peak (0.15 T) is found, not the backward one (−0.10 T). |
| Smooth, background on a loop | Run across the turning point. The effect was small in the test run (under 1 % of the signal), but it is wrong in principle. |
| Snake + `reverse=True` runs with `vault_layout: 2` | The way there and the way back are swapped on every odd row (10 of 21 rows). `plain` is True for them, so Copy Python (`zarro.open_vault`) has the same error. |
| Snake + `reverse=True` runs with `vault_layout: 3` | Data is right. `plain` is needlessly False, and `written_mask` of an unfinished run assumes the wrong visiting order. |
| Log sweeps | Linear axes only, so the data is squeezed against the left edge. Map colours already have a Log range (the colour range menu above the map). |

Thumbnails in Browse are drawn against the index and already look right for `reverse=True` runs. Those of layout-2
snake runs are fixed by step 1 (a cached `preview.json` made before the fix has to be made again).

## Step 1: read snake + reverse runs correctly (small, do it first)

File: `src/orchid_databrowser/runs.py`. Port what orchid's `src/orchid/vault.py` does since orchid commit `a8da191`
(`git show a8da191 -- src/orchid/vault.py` in the orchid repository):

- `VAULT_LAYOUT = 3`. Layout 1 (no key): snake scans stored in visiting order. Layout 2: every point at its
  coordinate, but an axis that comes back was also turned around on odd rows, which swaps its two halves. Layout 3:
  such an axis is never turned around, the way there is always first.
- `comes_back(*values)`: every controller on the axis has values equal to their own reverse.
- Per axis: `_turned` (runs backwards on odd rows in the data returned) and `_stored` (as stored, by layout); reorder
  when they differ. `read`, `written_mask` and `_scan_order` use these lists instead of `_legacy_snake`.
- `plain` (this package only): the vault has a manifest, nothing is reordered, and the manifest says `scan: snake`
  exactly when some axis is turned. So a layout-2 snake + reverse run becomes not plain, and a layout-3 one plain.
  The existing demo run without a recorded `scan` must stay not plain.

Also: `docs/data-format.md` (it says "write 2" for `vault_layout`; describe layout 3), and make sure old cached
thumbnails of the affected runs are not kept (`fresh()` in `thumbs.py` decides; raising its `VERSION` remakes every
thumbnail, so prefer a check for just these runs if it stays simple).

Tests: a layout-2 snake + reverse run reads with the way there first on every row; the same for `written_mask` of a
stopped run; layout 3 unchanged and plain; layout 1 as before; Copy Python's code gives the page's array.
`orchid/tests/test_snake_scan.py` has the matching cases. The demo writer in `tests/databrowser_data.py` can write
2-axis runs only from the spec, so a small helper for a 2-axis sweep is worth adding.

## Step 2: log scales (medium)

What the user gets, as in the live viewer:

- A button inside the X axis and Y axis fields of the plot form that reads the scale in use (`Linear auto`,
  `Log auto`, `Log`), with a menu Auto / Linear / Log. **The button keeps a fixed width whatever is chosen** (the
  user asked for this explicitly).
- Auto is the default and picks log when the coordinates are evenly spaced in log.
- On Line, Line cut and Multi-line plots the measured values (y) get Linear / Log, default Linear.
- Map colours: keep the existing Log range in the colour range menu; don't add a second control for it.
- No choice for time, index, stacked axes; a waterfall's values are always linear.

How:

- Copy the rule `log_spaced(values)` from `orchid/src/orchid/live/viewer/model.py` (all positive, at least four
  different values over at least a factor of five, much straighter in log than in linear; order and repeats don't
  matter). Compute it on the server and send it with each dimension from `/api/plot/run`; keep it out of JavaScript.
- Plot state: a `scales` dict, only for choices that differ from the default. Add it in `plot2dOut`, `plot2dIn` and
  the 1D path in `assets/js/plot/main.js` (hash and `workspace.json`). Older workspaces have none, so version 3 can
  stay.
- Drawing: Plotly's `type: 'log'`. About 20 calls use `l2p` / `p2l`, which are linear only; replace them with
  `d2p` / `p2d`, which take data values on both kinds of axis (checked in the bundled Plotly: identical on linear,
  right on log). They are in `map.js` (11 lines), `center.js` (4) and `events.js` (5; time axes, which stay linear).
- `paintMap` in `map.js` draws the image in one piece when the spacing is even. On a log axis use the cell-by-cell
  branch, with cell edges at the geometric mean of neighbours. `edges()` needs the same, so that the outer edge stays
  positive.
- Zoom: Plotly gives log axis ranges in log10. Keep `s.zoom` and `s.yzoom` in data units and convert at the edge
  (`plotly_relayout`, `applyZoom`, the first draw), because plots with the same x are zoomed together and one may be
  linear while another is log. `events.js` also reads `xa.range` directly.
- Values at or below 0 on a log axis are left out; say so on the plot if that hides points.
- Fixed ranges from the server (`y_range`) can start at or below 0: on a log axis use the positive values only.
- Processing and measurements keep using the real values, whatever the scale.

Check: hover, crosshair, pins (add, drag, type a value), linked zoom and reset, cuts along x and y, image export,
Copy Python (unchanged), a saved page reopened.

## Step 3: heatmaps there and back (largest)

What the user gets: a **Direction** field under an axis that comes back: Both (default), Forward, Backward,
Difference.

- *Both:* the two halves side by side, meeting at the turning point, the backward half mirrored, a thin line at the
  turn, and "B (T) · forward" / "B (T) · backward" under the halves. For y, one above the other. If both axes come
  back, four quadrants.
- *Forward*, *Backward:* one half on a normal axis.
- *Difference:* forward − backward at each value, colours centred on 0, never log, value named `Δ hall (mV)`; empty
  where the way back isn't measured yet, with a note when all of it is ("The way back is not measured yet").
- Titles as in the live viewer: "…, forward", "…, forward − backward".
- Against an index, and on stacked axes, nothing changes: they show the points in measured order.

How. **Don't copy the live viewer's two Plotly axes.** This page draws the map on its own canvas and does cursor,
pins, cuts, processing and measurements by position along a dimension. So split the dimension once, when the run is
read:

- A sweep axis of 162 points there and back becomes `B` with its 81 different values, times a direction (2). Port
  `there_and_back(values)` from the live viewer's `model.py`: it returns the two halves, handles a hand-made sweep
  whose turning point is measured once (it then belongs to both halves), and returns None for any other sweep.
- Turn the backward half around, so both halves share the same coordinates. Then `nearestIndex`, pins, cuts and
  every step in `process.py` are right without special cases, because each works on one half at a time.
- The direction is a choice of the plot, not a slider: it must not appear among the hidden dimensions.
- *Difference* is taken on the raw values, before the processing steps.
- Stacked axes, and an index on x, need the measured order, so the unsplit axis must stay available to them.
- On the page, *Both* draws the plane twice into one canvas, on one Plotly axis with an unfolded coordinate and its
  own tick labels, as stacked axes already do (`stackFirst`, `restack`). With a log scale the unfolded coordinate is
  in log10.
- The cursor stays a value of B and T. In *Both* the crosshair shows in both halves at the same B, which is the
  comparison one wants for hysteresis; the chip gives both values. Pins show in both halves too.
- A cut along T at the cursor's B draws both directions (two shades, see step 4). A cut along B is the loop.

Watch out for:

- Pins are saved as values, so old ones still fit. Slider positions (`at`) and the cursor are saved as **indices**
  into the measured axis: an old index `i` in the second half is `n − 1 − i` after the split.
- `readouts()`, `dims()`, `_Ctx.raw` (and its cache), `plan`, `plot_series`, `spec_for`, `spec_thumb` and
  `python_text` in `plot2d.py` all use the shape of the run. Saved previews and Copy Python must match the page.
- Copy Python has to show the split in plain numpy (`forward = hall[:, :81]`, `backward = hall[:, :80:-1]`).
- A run with one swept axis that comes back must stay on the 1D page: don't let the direction make `is_two_d` true.
- A run still being measured: the forward half fills first on every row.

## Step 4: lines there and back (medium)

- Lines, cuts and the 1D page (`plotdata.py`): *Both* draws the way there in the readout's colour and the way back
  in a second look (see "Decisions"), with a legend; the same Direction field with the same four choices.
- Processing runs on each half separately. Measurements are given for each direction, named, instead of one set for
  the loop.
- The 1D page's cursor is the measurement point, not a value, and "Hover follows the same measurement point in every
  plot". Keep that: hovering picks the nearest point on screen, from either half, instead of the first match by x.
- CSV export: keep one row per measured point in measured order, and add a direction column.
- Multi-line plots keep one colour per loop and get no Direction field (the live viewer does the same: the colours
  already say which line is which).

## Decisions the user still has to make

Ask before the step that needs them. The recommendation is first.

1. **The way back on lines (step 4):** a lighter shade of the same colour. The live viewer uses blue (`#2563EB`), but
   here a line's colour says which readout it is, and blue (`#0072B2`) is the first readout's. A dashed line is
   hard to read on dense, noisy data.
2. **Design (steps 2 and 3):** reuse the live viewer's agreed scale button and Direction field, and show the user
   screenshots after each step. The alternative is a design brief for The Architect first.
3. **Difference:** included above, as in the live viewer. It can be left out of step 3 and added later.

The user chose "Change the plan" for this plan without saying yet what should change, so confirm the order and the
scope before starting.

## Sample runs

orchid's scenarios make good test runs. In a scratch folder:

```python
import sys
import numpy as np
sys.path.insert(0, "<orchid repository>/examples")
from live_viewer_scenarios import ExperimentRunner, Procedure, Sim, Sweep, make_bench
from pathlib import Path

bench = make_bench(Path("<scratch>/data"), Sim(0))
B, T = np.linspace(-2, 2, 81), np.linspace(1.5, 9.5, 21)

def go(name, readout, *sweeps, **kw):
    ExperimentRunner().run(Procedure(name=name, bench=bench, readouts=[readout], sweeps=list(sweeps), **kw))

go("reverse_inner", "hall", Sweep("T", T), Sweep("B", B, reverse=True))
go("reverse_outer", "hall", Sweep("B", B, reverse=True), Sweep("T", T))
go("snake_reverse", "hall", Sweep("T", T), Sweep("B", B, reverse=True), snake=True)
go("reverse_line", "hall", Sweep("B", B, reverse=True))
go("logscan", "response", Sweep("P", np.geomspace(1e-6, 1e-2, 25)), Sweep("f", np.geomspace(1e3, 1e7, 61)))
```

For a `vault_layout: 2` run, do the same with orchid as it was before the fix: `git archive 262ce07 src` in the
orchid repository, unpacked into the scratch folder, `src/orchid/_version.py` copied in, and that `src` first on
`PYTHONPATH`. To see that a reader is right, compare it with `orchid.vault.open_run` on the same run.

Start the app on them with:

```bash
ORCHID_HOME=<scratch>/home python -m orchid_databrowser <scratch>/data --port 8095 --no-browser
```

## Where to look in orchid

| What | Where (orchid repository) |
|---|---|
| Snake + reverse reading | `src/orchid/vault.py`, commit `a8da191`, `tests/test_snake_scan.py` |
| Log scales, the scale button | `src/orchid/live/viewer/{model,builder}.py`, commits `262ce07` and `fa28176`; design notes in `docs/design/briefs/live-plotter-form/scale-menu.md` (not in git; on the user's computer) |
| Heatmaps there and back | commit `cfd8c9d`, `tests/test_viewer_directions.py` |
| Difference, two-colour lines | commit `051cc93` |
| How it reads to the user | `docs/orchid.md`, the live viewer's section |
