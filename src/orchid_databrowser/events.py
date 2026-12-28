"""Events of a monitor run for the Plot page (brief plot-1d/events).

A monitor run may have ``events.yaml``: the parameter changes recorded while it ran, each with ``time`` (Unix
seconds), ``elapsed``, ``param`` and ``value`` (as ``docs/data-format.md`` describes). The page gets them with the run:
``t`` is the event's time on the plots' time axis (``time`` minus the run's first sample time; ``elapsed`` when an
event has no ``time``), and each parameter once, in order of first appearance, with its kind (``number``,
``bool`` when every value is true/false, ``text`` when any value is a string), unit, count and range.

An action (``kind: action``) is one event for all it did: ``param`` is its name, ``value`` ``done`` or ``failed`` and
``set`` the ``[controller, value]`` pairs it set, which orchid logs nowhere else. Its item keeps them (``set``, the last
value of each controller), they count as values of those controllers, and the action's own kind is ``action``.

``events.yaml`` has no units. A parameter's unit is the first of (E6): a ``unit`` on one of its events; this run's
``procedure.yaml`` (a sweep controller or a readout of that name); the newest other run in the same root that
sweeps a controller of that name, on the same fridge first.
"""

from __future__ import annotations

import os

import yaml

FILE = "events.yaml"
MAX_EVENTS = 100_000                      # a file larger than this isn't read whole into the page


def read(run_dir: str) -> list[dict] | None:
    """The run's events as written, or None when it has no ``events.yaml`` (or the file isn't a list)."""
    path = os.path.join(run_dir, FILE)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, list):
        return None
    return [e for e in data[:MAX_EVENTS] if isinstance(e, dict) and isinstance(e.get("param"), str) and e["param"]]


def kind_of(values: list) -> str:
    """``bool`` when every value is true/false, ``text`` when any is a string, else ``number``."""
    if values and all(isinstance(v, bool) for v in values):
        return "bool"
    if any(isinstance(v, str) for v in values):
        return "text"
    return "number"


def _number(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _plain(value):
    return value if value is None or isinstance(value, (bool, int, float, str)) else str(value)


def _set_by_action(event: dict) -> list[list] | None:
    """What an action set, ``[[controller, value], ...]``: the last value of each controller. None if not an action."""
    if event.get("kind") != "action":
        return None
    last: dict = {}
    pairs = event.get("set")
    for pair in pairs if isinstance(pairs, list) else []:
        if isinstance(pair, (list, tuple)) and len(pair) == 2 and isinstance(pair[0], str) and pair[0]:
            last.pop(pair[0], None)
            last[pair[0]] = _plain(pair[1])
    return [[name, value] for name, value in last.items()]


def _own_units(run) -> dict:
    """Units this run records for its controllers and readouts (procedure.yaml)."""
    out = {}
    try:
        for name, axis in (run.axes or {}).items():
            unit = (getattr(run, "control_units", {}) or {}).get(name, getattr(axis, "unit", None))
            if isinstance(unit, str) and unit:
                out[name] = unit
    except Exception:                         # noqa: BLE001 - a monitor has no axes; a half-read run says nothing
        pass
    try:
        for name, r in (run.readouts or {}).items():
            if isinstance(r.unit, str) and r.unit:
                out.setdefault(name, r.unit)
    except Exception:                         # noqa: BLE001
        pass
    return out


def units_from_runs(names: set, entries: list[dict], *, fridge: str | None, started: str | None, skip: str | None) -> dict:
    """``{name: (unit, run path)}`` from other runs' sweep controllers: the newest run first (by start time), on
    ``fridge`` first, runs that started after this one last."""
    out: dict = {}
    cands = sorted((e for e in entries if e.get("path") != skip and e.get("kind") != "monitor"),
                   key=lambda e: e.get("started") or "", reverse=True)                  # newest first
    cands.sort(key=lambda e: (e.get("fridge") != fridge, bool(started and (e.get("started") or "") > started)))
    for e in cands:
        for axis in e.get("axes") or []:
            for c in axis.get("ctrls") or []:
                n, u = c.get("name"), c.get("unit")
                if n in names and n not in out and isinstance(u, str) and u:
                    out[n] = (u, e["path"])
        if len(out) == len(names):
            break
    return out


def describe(run_dir: str, run, entries: list[dict] | None = None, rel: str | None = None) -> dict | None:
    """What the page needs: ``{"list": [{t, param, value}], "params": [...], "count": n}``, or None for a run
    without events (sweeps never have any)."""
    if getattr(run, "kind", None) != "monitor":
        return None
    raw = read(run_dir)
    if raw is None:
        return None
    try:
        t0 = float(run.time[0]) if len(run.time) else None
    except Exception:                         # noqa: BLE001 - no samples written: fall back to elapsed
        t0 = None
    items, params, order = [], {}, []

    def param(name: str) -> dict:
        if name not in params:
            params[name] = {"name": name, "values": [], "unit": None, "from": None, "action": False}
            order.append(name)
        return params[name]

    for e in raw:
        t = e.get("time")
        if isinstance(t, (int, float)) and t0 is not None:
            t = float(t) - t0
        else:
            t = _number(e.get("elapsed"))
        if t is None:
            continue
        value, name, pairs = _plain(e.get("value")), e["param"], _set_by_action(e)
        p = param(name)
        p["values"].append(value)
        if p["unit"] is None and isinstance(e.get("unit"), str) and e["unit"]:
            p["unit"], p["from"] = e["unit"], "event"
        item = {"t": round(t, 6), "param": name, "value": value}
        if pairs is not None:
            p["action"], item["set"] = True, pairs
            for controller, v in pairs:
                param(controller)["values"].append(v)
        items.append(item)
    items.sort(key=lambda x: x["t"])                       # stable: same-time events keep their file order
    own = _own_units(run)
    for name in order:
        p = params[name]
        if p["unit"] is None and name in own:
            p["unit"], p["from"] = own[name], "run"
    missing = {n for n in order if params[n]["unit"] is None and not params[n]["action"] and kind_of(params[n]["values"]) == "number"}
    if missing and entries:
        meta = next((e for e in entries if e.get("path") == rel), {})
        found = units_from_runs(missing, entries, fridge=meta.get("fridge") or getattr(run, "fridge", None),
                                started=meta.get("started"), skip=rel)
        for n, (u, path) in found.items():
            params[n]["unit"], params[n]["from"] = u, path
    out_params = []
    for name in order:
        p = params[name]
        kind = "action" if p["action"] else kind_of(p["values"])
        nums = [v for v in (_number(x) for x in p["values"]) if v is not None]
        out_params.append({"name": name, "kind": kind, "unit": p["unit"] if kind == "number" else None,
                           "unit_from": p["from"] if kind == "number" else None, "count": len(p["values"]),
                           "min": min(nums) if kind == "number" and nums else None,
                           "max": max(nums) if kind == "number" and nums else None})
    try:
        end = float(run.time[-1]) - t0 if t0 is not None else None
    except Exception:                         # noqa: BLE001
        end = None
    end = max([x for x in [end, *(i["t"] for i in items[-1:])] if x is not None], default=0.0)
    return {"list": items, "params": out_params, "count": len(items), "end": round(end, 6)}


def python_lines(run_dir: str, path_text: str) -> tuple[str, list[str]]:
    """Copy Python's import and lines for the run's events (E7), or ("", []) for a run without events.
    ``path_text`` is the events file's path as a Python string; the snippet reads it with plain pyyaml."""
    if not os.path.isfile(os.path.join(run_dir, FILE)):
        return "", []
    return ("import yaml",
            ["", "# Events (events.yaml): t on the plots' time axis is e['time'] - run.time[0]",
             f"events = yaml.safe_load(open({path_text})) or []".ljust(44) + "  # list of dicts: time, elapsed, param, value"])
