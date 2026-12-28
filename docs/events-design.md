# How events are shown on plots, and how to bring it to the live plotter

A monitor run can change controllers while it records (`bench["Vgt"] = 0.25`). Each change is an **event**. This file describes how the Data Browser's Plot page shows them, with the exact sizes, colours and rules, then what it takes to do the same in orchid's live viewer.

It is written for someone working in the orchid repository. Part 1 is the design, part 2 is our code, part 3 is the live viewer.

![The Plot page of a monitor run with events](images/events-plot-page.png)

## The idea

A readout against time raises one question at every jump: *what was changed here?* Four parts answer it, from a glance to the exact numbers:

| Part | Where | Answers |
|---|---|---|
| **Event strip** | above every plot against time | when did something change? |
| **State lanes** | under the lowest plot against time | what was each parameter set to at that time? |
| **Events list** | side panel, List or State | what exactly changed, from what to what? |
| **Selected event** | a line through all of them | is this jump that change? |

Three rules hold them together:

- **One time axis.** Strip, data and lanes share the plot's left edge, width and zoom, so a vertical line means the same time in all of them.
- **One colour per parameter**, the same in the strip, lane, chip and list, and never the colour of a plotted line.
- **Events never cover the data.** They sit above and below it. Only the selected event draws through the plot.

---

# Part 1. The design

## Data

Each event has a time, a parameter and a value. Times are **seconds from the run's first sample**, which is the zero of the plots' time axis.

A parameter's kind comes from all of its values, and decides how it is drawn:

| Kind | When | Lane |
|---|---|---|
| on/off | every value is true or false | bands |
| text | any value is a string | labelled segments |
| number | anything else | a step line |
| action | logged with `kind: action` | none: it holds no value |

An action's event also says what it set. Those values count as changes of the controllers, at the action's time.

From the list of events we work out three things:

- **From → to.** The parameter's value before the event. Its first event has no "from".
- **State.** The value of every parameter after each event. A parameter not set yet is empty, not zero.
- **Segments.** A parameter's value holds from its event to its next one, and the last value holds to the end of the run. Neighbours with the same value are joined.

## Colours

- Colours come from the Okabe–Ito list: `#0072B2` `#E69F00` `#CC79A7` `#56B4E9` `#009E73` `#D55E00`.
- Parameters get them in order of first appearance. Colours of plotted lines are skipped, and the colours of the run's readouts are used last.
- When they run out, the next parameter is ink `#181817`, and all later ones are grey `#8E8E88`. No other colour repeats.
- **A parameter keeps its colour** once it has one: while plots are edited, when a parameter is added, and between visits.
- Text is ink or grey, not the parameter's colour. The lane's name is the one exception.

| Use of the colour | Opacity |
|---|---|
| tick, step line, selected line, dot, switch that is on | 100 % |
| pill and changed value (background) | 16 % |
| on band in a lane | 22 % |
| text segments, alternating | 12 % and 24 % |

## Event strip

- 14 px high, radius 4, background `#EFEFEC`, 8 px above the data, as wide as the data. The plot's top margin grows by 22 px to make room.
- One tick per event: 1.5 × 8 px, centred vertically.
- **Selected tick:** 3 × 14 px, with 1.5 px of white on each side so it stands out among dense ticks.
- **Hover:** the nearest event within 4 px. A dark tooltip reads `5.01 s · Vgt −0.5 → 0.25 V`, or `5.01 s · RF on`.
- **Click:** selects the event and opens the Events panel.

The strip shows *when*, not *what*. With several hundred events the ticks run together (see the picture), and the lanes and list do the work.

## State lanes

- One lane per parameter, 26 px high with 4 px between them, in order of first appearance.
- Background `#FBFBFA`, 1 px inner edge at 10 % ink, radius 5.
- The name sits in the plot's left margin, right-aligned, ending 8 px before the lane: mono 12 px, medium, in the parameter's colour.

| Kind | Drawn as | Text at the right |
|---|---|---|
| number | 1.5 px step line, scaled to the parameter's own min and max, 4 px clear at top and bottom | `−0.5 … 0.5 V`; if it never changes, a line in the middle and `constant 0.3 T` |
| on/off | a band where it is on, nothing where it is off | `on/off` |
| text | tinted segments with the value inside (mono 11 px, cut with "…", left out below 14 px) | none |

The text at the right is mono 10 px, muted, on an 88 % white backing so the line doesn't cut through it.

Nothing is drawn before a parameter's first event, because its value isn't known from the events.

**Where they go.** There is one block of lanes, not one per plot. It belongs to the lowest plot against time, between its data and its time axis:

```text
   ┌ strip ─────────────────────┐   14 px, then 8 px
   ┌────────────────────────────┐
   │ data                       │
   └────────────────────────────┘
                                    10 px
Vgt ▕ ▔▔▔▁▁▁▔▔▔▁▁▁      −0.5…0.5 ▏  26 px
RF  ▕ ▒▒▒   ▒▒▒   ▒▒▒     on/off ▏  26 px, 4 px between
                                    10 px
    0        10        20       30  tick labels, moved down
              time (s)
    ● t 17.83 s · RF off            event chip, 32 px of room
```

The time axis is below the lanes, so its labels serve both. That plot becomes taller by the lanes' height, so its data doesn't shrink; the other plots share what is left.

## Events panel

From top to bottom:

1. **Count:** `164 of 262 events`, muted.
2. **Parameter chips:** a dot, the name and its count (`Vgt 98`), 28 px high. A click hides that parameter everywhere: ticks, lane, rows and column. A hidden chip is flat with a grey dot.
3. **Show state lanes under the plots:** a checkbox, on at first.
4. **List | State:** a two-way switch.
5. **The table,** which fills the rest of the panel, at least 320 px. Its header stays in place. Rows are 30 px.

**List** has one row per event, oldest first:

| t (s) | | from | | to | |
|---|---|---|---|---|---|
| 15.22 | Vgt | 0.25 | → | **0.5** | V |
| 15.37 | RF | | | off (small switch) | |
| 15.52 | B | 0.3 | → | 0.3 (muted) | T |

- "to" is the strongest text in the row, "from" is muted.
- A value set again to what it already was is muted: it happened, but it changed nothing.
- On/off shows as a 22 × 12 px switch with `on` or `off`, without a "from".
- An action's row says what it set (`RF off, Vgt 0 V`), whole on hover.

**State** has one column per parameter:

<img src="images/events-state-view.png" width="300" alt="The State view">

- The value that changed is boxed in its colour and bold. The others are faint (`#A8A8A2`).
- On/off shows only in the row where it changed.
- An action's row has a box for every value it set, and `done` or `failed` in the action's own column.
- The time column stays in place when the table scrolls sideways.

## Selecting an event

A click on a tick or a row, or ↑ ↓ Home End in the table, selects one event. Then:

- a 2 px line in its colour runs through every plot against time and every lane;
- each plot's value readout moves to the sample nearest the event, so its value at that moment is readable;
- a dark chip under the lowest time axis says what it was: `● t 17.83 s · RF off`;
- its row is highlighted and scrolled into view.

**The zoom never changes.** If the event is outside a zoomed view, the view slides over at the same width. Esc clears the selection.

A run without events shows none of this and keeps no room for it.

---

# Part 2. How the Data Browser does it

| File | What it does |
|---|---|
| `src/orchid_databrowser/events.py` | reads `events.yaml`; times, kinds, units, min and max |
| `src/orchid_databrowser/assets/js/plot/events.js` | everything drawn, and the pure functions behind it |
| `src/orchid_databrowser/assets/js/plot/main.js` | `selectEvent`, `toggleEvParam`, `setEvLanes`, `setEvView` |
| `src/orchid_databrowser/assets/js/plot/center.js` | `topped`, `xRoom`, `placeRoom`, `fitHeight`: the room around the plots |
| `src/orchid_databrowser/assets/databrowser.css` | the `.ev-*` styles |
| `tests/test_databrowser_events.py` | the tests |

**The server** sends the events with the run:

```json
{"list": [{"t": 5.01, "param": "Vgt", "value": 0.25}],
 "params": [{"name": "Vgt", "kind": "number", "unit": "V", "unit_from": "run", "count": 98, "min": -0.5, "max": 0.5}],
 "count": 262, "end": 40.0}
```

**Pure functions** in `events.js`, easy to port because they know nothing about the page:

| Function | Gives |
|---|---|
| `paramColours(names, plotted, slots, saved)` | the colour of each parameter |
| `eventRows(list)` | each event with its `from`, `first` and the state after it |
| `stateCells(row, params)` | what each State cell shows: changed, faint, switch or empty |
| `segments(list, name, end)` | the stretches a lane draws |
| `nearestK(times, t)` | the sample nearest an event |
| `eventText(row, param)` | `5.01 s · Vgt −0.5 → 0.25 V` |

**Drawing.** Strip, line and lanes are our own HTML and SVG laid over Plotly, not Plotly traces. After every draw or zoom they are placed from Plotly's x axis: `_offset` and `_length` for the edges, `l2p(t)` for a time's pixel. This gives exact pixel sizes, and selecting an event doesn't redraw the plot.

**Room.** The plot's top margin grows for the strip. The lowest time plot's bottom margin grows for the lanes and the chip, and Plotly's `ticklabelstandoff` pushes the tick labels below the lanes.

**Remembered** in the page's URL and the run's `workspace.json`: the selected event, List or State, hidden parameters, lanes on or off, and the colours.

---

# Part 3. The live plotter

Read from orchid's `src/orchid/live/viewer/` on 2026-12-27.

## What it has today

| | Live viewer | Data Browser |
|---|---|---|
| Strip above plots against time | yes: ◆ setpoint, ▲ on, ▽ off, ■ action | yes: ticks |
| State lanes | **no** | yes |
| List | newest first; new value only | oldest first; from → to |
| State table | **no** | yes |
| Filter | All / Setpoints / Toggles | one chip per parameter |
| Selection | several at once, with a guide and a label each | one, with a line through plots and lanes |
| Compare readings between events | **yes**, Settled or At event | no |
| Hovering a row highlights its marker | **yes** | no |
| Actions (`kind: action`) | **yes**, own marker; what it set is on hover | a tick and a row; what it set moves the lanes |
| Colours | 12 per light or dark theme, then they repeat | six, then ink and grey |

## What I suggest

**Add:** the state lanes first, since they are the biggest gain and touch the least. Then from → to in the list, the parameter chips, and the State view.

**Keep:** the compare panel, selecting several events, hovering between row and marker, the marker shapes, and newest first while a run is live. They suit watching a run, and the lanes don't conflict with them.

**Adapt:**

- **Colours.** Keep the live viewer's own palettes, which are tuned to its light and dark themes, and take over the rules: skip plotted colours, and use ink then grey instead of repeating. The opacities above work on either background, but check them on the dark themes.
- **Theme values.** Use the theme's `panel`, `hairline`, `ink`, `ink_mute` and `accent` where this file gives a fixed background, edge, text or selection colour.
- **Time.** Our list shows `17.83`, the live log `00:17.8`. Keep whichever the plots' time axis uses, so a row can be matched to the axis.

## Drawing the lanes there

The live viewer builds its figures in Python and sends them whole. So draw the lanes **inside the Plotly figure, as shapes in the bottom margin**, instead of porting our HTML layer. A shape can take its x from the time axis and its height in pixels:

```python
LANE_H, LANE_GAP, LANES_GAP = 26, 4, 10
room = n * LANE_H + (n - 1) * LANE_GAP + 2 * LANES_GAP      # n lanes

fig.update_layout(margin_b=MARGIN["b"] + room)
fig.update_xaxes(ticklabelstandoff=room, row=2, col=1)      # the time axis moves below the lanes

def lane(k):                                                # pixels above the bottom of the data: negative
    top = -(LANES_GAP + k * (LANE_H + LANE_GAP))
    return top - LANE_H, top

px = dict(yref="paper", ysizemode="pixel", yanchor=0)
lo, hi = lane(0)
fig.add_shape(type="rect", xref="x2 domain", x0=0, x1=1, y0=lo, y1=hi, **px)                       # the lane
fig.add_shape(type="path", xref="x2", path=f"M5,{lo + 4}H15V{hi - 4}H30", line_color=colour, **px)  # number: steps
fig.add_shape(type="rect", xref="x2", x0=8, x1=20, y0=lo, y1=hi, fillcolor=colour, opacity=.22, line_width=0, **px)   # on
fig.add_annotation(xref="paper", x=0, xshift=-8, yref="paper", y=0, yshift=(lo + hi) / 2,
                   xanchor="right", yanchor="middle", text=name, showarrow=False)                  # its name
```

I tried this in a small test figure with one plot, using the Plotly in the `orchid` environment: the lanes keep their pixel height, are clipped at the plot's edges, and the time axis lands below them. I haven't tried it inside the live viewer. There, the axis is `x2`, because the strip is a subplot above the data.

It fits what is there: `_monitor` in `figures.py` already draws the strip, the guides and the chips this way.

Four things to watch:

- **Height.** The card must grow by `room`, or the data shrinks as parameters appear.
- **Left margin.** It is 48 px, enough for about five characters. Cut longer names with "…" and give the whole name on hover.
- **Plotly version.** `ticklabelstandoff` is in the versions installed now (plotly 6.7.0 in orchid's `.venv`, 7.1.0 in the conda environment). `pyproject.toml` allows `plotly>=5.0`, whose oldest versions don't have it, so raise that minimum.
- **One plot has the lanes.** Use the *lowest* plot against time. The label chips stay on the top one.

## What changes because the run is live

- **The end moves.** The last value holds to the newest sample, so every lane's last stretch grows with the data. Use the last sample's time as `end`.
- **The plot can show a window** (the last N seconds). The value at its left edge comes from an event *before* the window. Work out segments from all events, then cut them to the window. Taking only the events in view would leave the start of the lane blank.
- **Parameters appear during the run.** Each new one adds a lane and changes the plot's height. Give colours and lanes in order of first appearance, so existing ones never move.
- **A lane's range can grow** when a value goes beyond its min or max. The line then rescales, which is fine: the text at the right says so.
- **Don't move what is being read.** The log already stands still while the pointer is on it. Do the same for the State table.
- **Units are easy.** The publisher sends the controller's unit with the event, so our search through other runs isn't needed.

## Actions set values too

When an action sets a controller, orchid logs **one** event for the action, with the changes in its `set` list. It logs no separate event per controller.

So a lane built only from events named `Vgt` goes wrong after an action that set `Vgt`: it keeps showing the old value. When working out segments and state, apply each action's `set` pairs as changes at the action's time. An action itself needs a tick and a row, but no lane, since it holds no value. (The live viewer keeps only the last 50 pairs of an action.)

The Data Browser does this: `_set_by_action` in `events.py` keeps the last value of each controller, and `changesOf` in `events.js` gives an event's changes to the lanes, the State view and the "from" of later events.

## The value before the first event

Our lanes start empty. orchid writes every controller's value at the start of a run to `metadata.yaml` (`controllers`), unless that is switched off. With those values a lane could start at the left edge, and the first event could have a "from". Neither viewer uses them today, and the live messages would have to carry them.

## Order of work

1. **Pure functions** in `viewer/events.py`: segments, state after each event, from → to, with actions' `set` applied. Test them without a page.
2. **State lanes** in `figures.py`, with a switch to turn them off.
3. **Selected events** drawn through the lanes as well as the plots.
4. **The list:** from → to, muted repeats, on/off switches.
5. **Parameter chips** in place of All / Setpoints / Toggles.
6. **List | State.**

Steps 1 to 3 are useful on their own.

## Tests worth having

- Segments: equal neighbours joined, last value held to the newest sample, a window that starts between two events.
- State: a parameter not set yet is empty; an action's `set` changes the state.
- Kinds: all true/false, any string, a number that never changes.
- Colours: never a plotted line's, never repeated before grey, unchanged when a parameter appears.
- Lanes: as many as shown parameters, on the lowest plot against time only, none for a run without events.
- Many events: 262 events of four parameters is a good real case (`2026-12-04/bluefors/0002` in orchid's `docs/design/data`).

## To decide first

1. **Selection:** keep several at once in the live viewer (suggested), or one as here?
2. **Markers:** keep the shapes (suggested; they tell on from off), or plain ticks, which stay readable with more events?
3. **Lanes on at first?** Suggested yes, as here. With many parameters they take 30 px each.
