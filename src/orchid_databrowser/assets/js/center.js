// Center pane: the scope header, the Hours bar (a day with runs in more than one hour, polish-09 H1), then the runs as
// list rows. One day is grouped by start hour (polish-07 L5); Starred and All days by <date> · <fridge>, or by <date>
// with a fridge chosen. The list is the only view (polish-04 L1). It is
// virtualised: the layout is computed as blocks with fixed heights, and only the blocks in view (plus about a
// screen ahead) are in the DOM. Blocks keep their element while their content is unchanged. The list is one card;
// each group's heading is a row inside it (polish-07 follow-up; none when a day's runs all started in one hour, polish-08
// R4), and the heading of the group at the top stays
// pinned while its rows scroll (a copy drawn over the list, the same size, pushed up by the next one).

import { clock, duration, esc, fridgeColour, pct, shortId, took } from './format.js';
import { icons } from './icons.js';
import { byHour, dayLabel, fridgeCounts, hourSpan, items, scopeRuns, scopeStars, filterRuns, sections, seriesRange, seriesTimes, thin } from './model.js';
import { drawInto } from './thumbs.js';

// A group heading is a 34 px row inside the list card, with no gap around it; a run is one 40 px line (polish-08 R1).
// The card has no inner padding, so rows reach its edges (B5).
const SEC_H = 34, ROW_H = 40, CARD_Y = 4;
// A heading under a row has 7 px of that row's own empty space above it (40 px around a 26 px thumbnail); the card's
// first heading gets the same (R4).
const LEAD = 7;
// The pinned heading is the heading row itself, drawn at the top: it takes over as soon as the heading reaches
// the top edge, and the next heading pushes it out 1:1.
const PIN_H = SEC_H;

function secHead(b) {
  return `<h2 class="sec-head${b.hourly ? ' hour' : ''}"><span class="sec-name${b.hourly ? ' mono' : ''}">${esc(b.name)}</span><span class="sec-meta">${esc(b.meta)}</span></h2>`;
}

// B8: the sort choices, in menu order. `value` is what the URL keeps.
const SORTS = [
  { value: '', label: 'Newest first', hint: 'run ID' },
  { value: 'oldest', label: 'Oldest first', hint: 'run ID' },
  { value: 'started', label: 'Start time', hint: 'newest first' },
];

function written(app, run) {
  if (run.written !== null && run.written !== undefined) return run.written;
  const rec = app.thumbs.get(run.path);
  return rec ? rec.written : null;
}

function statusBadge(app, run, cls = 'badge') {
  if (run.status === 'completed') return '';
  const w = written(app, run);
  const text = run.status + (w !== null && w !== undefined && run.kind !== 'monitor' ? ` · ${pct(w)}` : '');
  return `<span class="${cls} status s-${run.status}">${esc(text)}</span>`;
}

function readoutNames(run) { return run.readouts.map(r => r.name).join(' · '); }

function star(app, run, extra = '') {
  const on = app.starred.has(run.path);
  return `<button type="button" class="star ${on ? 'on' : ''} ${extra}" data-act="star" data-path="${esc(run.path)}" data-fid="star:${esc(run.path)}" ` +
    `aria-pressed="${on}" aria-label="${on ? 'Unstar' : 'Star'} run ${esc(shortId(run.id))}" title="${on ? 'Unstar' : 'Star'} (S)">${on ? icons.starFilled : icons.star}</button>`;
}

// One line of squares, oldest to newest (drawn right to left, so newest first here). A long series (polish-07: ×40 in an hour) shows its newest 5 and `+N`,
// whose tooltip counts the rest by status.
const SQ_MAX = 6;
function squares(app, runs) {
  const shown = runs.length > SQ_MAX ? runs.slice(0, SQ_MAX - 1) : runs, rest = runs.slice(shown.length);
  const by = {};
  for (const r of rest) by[r.status] = (by[r.status] || 0) + 1;
  const more = rest.length ? `<span class="sq-more mono" title="${rest.length} earlier: ${esc(Object.entries(by).map(([k, v]) => `${v} ${k}`).join(', '))}">+${rest.length}</span>` : '';
  return `<span class="squares">${shown.map(r =>
    `<i class="sq s-${r.status} ${app.s.sel === r.path ? 'sel' : ''}" title="${esc(shortId(r.id))} · ${esc(r.status)}"></i>`).join('')}${more}</span>`;
}

function timeRange(runs) {
  const [a, b] = seriesTimes(runs);
  return a ? (clock(a) === clock(b) ? clock(a) : `${clock(a)}–${clock(b)}`) : '—';
}

// ── list rows ────────────────────────────────────────────────────────

// One line per run (polish-08 R1): star, ID, preview, procedure with its readout and a badge unless it completed, grid,
// start, took. When the rows under one heading mix fridges (polish-09 F2) the ID is followed by the fridge: its colour
// dot and name.
const ridCell = (id, fridge, cls = '', folder = id) => `<span class="rid mono"><span class="rno${cls}"${folder === id ? '' : ` title="${esc(folder)}"`}>${esc(id)}</span>` +
  `${fridge === undefined ? '' : `<span class="rfr"><i style="background:${fridgeColour(fridge)}"></i><span>${esc(fridge)}</span></span>`}</span>`;
const selbar = '<span class="selbar" aria-hidden="true"></span>';
const thumbCell = path => `<span class="well mini thumb" data-thumb="${esc(path)}"></span>`;
const what = r => `<span class="rname">${esc(r.name)}</span><span class="rreads">${esc(readoutNames(r))}</span>`;
const whatTip = r => esc([r.name, readoutNames(r)].filter(Boolean).join(' · '));
const gridCell = r => `<span class="rgrid mono" title="${esc(r.grid)}">${esc(r.grid)}</span>`;

function runRow(app, it, fr) {
  const r = it.run, sel = app.s.sel === r.path;
  const said = `Run ${shortId(r.id)} ${r.name}${fr ? `, ${r.fridge}` : ''}${r.status === 'completed' ? '' : `, ${r.status}`}`;
  return `<div class="row-wrap ${it.child ? 'child' : ''} ${sel ? 'selected' : ''}" data-path="${esc(r.path)}">${sel ? selbar : ''}
    <button type="button" class="lrow" data-act="select" data-path="${esc(r.path)}" data-fid="row:${esc(r.path)}" aria-pressed="${sel}" aria-label="${esc(said)}">
      <span class="rstar"></span>${ridCell(shortId(r.id), fr ? r.fridge : undefined, '', r.id)}${thumbCell(r.path)}
      <span class="rmain" title="${whatTip(r)}">${what(r)}${statusBadge(app, r, 'ibadge')}</span>${gridCell(r)}
      <span class="rtime mono">${clock(r.started)}</span><span class="rtook mono" title="${duration(r.dur)}">${took(r.dur)}</span>
    </button>${star(app, r)}</div>`;
}

function seriesRow(app, it, fr) {
  const r = it.latest, sel = it.runs.some(m => m.path === app.s.sel);
  return `<div class="row-wrap series ${sel ? 'has-sel' : ''}">
    <button type="button" class="lrow" data-act="series" data-series="${esc(it.id)}" data-fid="${esc(it.key)}" aria-expanded="${it.open}">
      <span class="chev ${it.open ? 'open' : ''}">${icons.chevron}</span>${ridCell(seriesRange(it.runs), fr ? r.fridge : undefined, ' range')}${thumbCell(r.path)}
      <span class="rmain" title="${whatTip(r)}">${what(r)}<span class="ibadge count">× ${it.runs.length}</span>${squares(app, it.runs)}</span>${gridCell(r)}
      <span class="rtime rspan mono">${timeRange(it.runs)}</span>
    </button></div>`;
}

function missingRow(path) {
  return `<div class="row-wrap missing"><div class="lrow"><span class="rstar"></span><span class="rid mono"><span class="rno">${esc(shortId(path.split('/').pop()))}</span></span>
    <span class="rmain"><span class="rname">missing</span><span class="rgrid mono" title="${esc(path)}">${esc(path)}</span></span></div>
    <button type="button" class="key small" data-act="unstar" data-path="${esc(path)}" data-fid="unstar:${esc(path)}">Unstar</button></div>`;
}

// ── nothing to list (polish-09 F4) ───────────────────────────────────

const EMPTY_H = 216;
function emptyHtml(app, scoped) {
  const s = app.s, f = s.fridge;
  if (scoped.length) return '<div class="well empty">No runs match these filters.</div>';
  const others = fridgeCounts(scopeRuns(app.runs, { ...s, fridge: null }, app.starred)).sort((a, b) => b[1] - a[1]);
  const n = others.reduce((t, o) => t + o[1], 0), on = f ? `${esc(f)} ` : '';
  const what = s.day === 'starred' ? `No starred ${on}runs` : s.day === 'all' ? `No ${on}runs in this root` : `No ${n ? on : ''}runs on ${esc(s.day)}`;
  if (!f || !n) return `<div class="none"><p class="none-what">${what}</p></div>`;
  const has = s.day === 'starred' ? `There ${n === 1 ? 'is' : 'are'} ${thin(n)} starred` : `This ${s.day === 'all' ? 'root' : 'day'} has ${thin(n)}`;
  return `<div class="none"><p class="none-what">${what}</p>
      <p>${has} run${n === 1 ? '' : 's'} on ${others.length > 1 ? 'other fridges' : 'another fridge'}.</p>
      <button type="button" class="key" data-act="fridge" data-fridge="${esc(others[0][0])}" data-fid="none:fridge"><span class="fr-ic" style="color:${fridgeColour(others[0][0])}">${icons.fridge}</span><span class="none-to">Show ${thin(others[0][1])} on ${esc(others[0][0])}</span></button>${others.length > 1 ? `
      <p class="none-all">or <button type="button" class="link" data-act="fridge" data-fridge="" data-fid="none:all">All fridges</button></p>` : ''}</div>`;
}

// ── root states (polish-02 R6) ───────────────────────────────────────

const STATE_H = 320, SCAN_H = 132;
const WHOLE = new Set(['missing', 'empty', 'noroots']);       // states that replace the list

function stateHtml(app, state) {
  const r = app.rootInfo(), name = esc(r?.name || ''), path = `<p class="st-path mono">${esc(r?.path || '')}</p>`;
  if (state === 'noroots') return `<div class="state">
      <h1 class="st-title">Add a data root</h1>
      <p class="st-hint">Paste the folder that holds your <span class="mono">&lt;date&gt;</span> folders, local or on the NAS.</p>
      <button type="button" class="key go" data-act="add-root" data-fid="center-add">${icons.plus}Add root…</button></div>`;
  if (state === 'missing' && r?.kind === 'nas') return `<div class="state">
      <h1 class="st-title"><span class="dot off" aria-hidden="true"></span><span><span class="mono">${name}</span> isn't mounted</span></h1>
      <p class="st-hint">Connect to the share (Finder: Go › Connect to Server; Windows: open the drive in Explorer). Runs appear here by themselves once it's back.</p>
      ${path}</div>`;
  if (state === 'missing') return `<div class="state">
      <h1 class="st-title"><span><span class="mono">${name}</span> isn't there any more</span></h1>
      ${path}
      <button type="button" class="key" data-act="forget" data-root="${esc(r?.id || '')}" data-fid="center-forget">Forget this root</button></div>`;
  return `<div class="state">
      <h1 class="st-title">No runs in this folder yet</h1>
      <p class="st-hint">Runs are saved as <span class="mono">&lt;date&gt;/&lt;fridge&gt;/&lt;run&gt;/vault.zarr</span>. They'll appear here as they start.</p>
      ${path}</div>`;
}

function scanHtml(app) {
  const n = app.runs.length;
  return `<div class="scan" role="status">
      <div class="scan-top"><p class="scan-title">Scanning <span class="mono">${esc(app.rootInfo()?.name || '')}</span>…</p>
        <p class="scan-count mono">${n} run${n === 1 ? '' : 's'}</p></div>
      <div class="scan-bar" aria-hidden="true"><i></i></div>
      <p class="st-hint">Days fill in as they're found. You can browse what's listed already.</p></div>`;
}

// ── the pane ─────────────────────────────────────────────────────────

export class Center {
  constructor(el, app) {
    this.el = el; this.app = app;
    // The tools are built once and updated in place, so the sort menu stays open (and focused) through a re-render.
    el.innerHTML = `<div class="center-head">
        <div class="ch-title"><h1></h1><p class="meta"></p></div>
        <div class="ch-tools">
          <div class="sortbox">
            <button type="button" class="key sort-key" data-fid="sort" aria-haspopup="listbox" aria-expanded="false" aria-controls="sort-menu"
              aria-label="Sort">${icons.sort}<span class="sort-label"></span><span class="sort-chev">${icons.chevDown}</span></button>
            <div class="sort-menu" id="sort-menu" role="listbox" aria-label="Sort" hidden>${SORTS.map((o, i) =>
              `<div class="sort-opt" role="option" tabindex="-1" id="sort-opt-${i}" data-value="${o.value}"><span class="sort-check">${icons.check}</span>` +
              `<span class="sort-name">${o.label}</span><span class="sort-hint">${o.hint}</span></div>`).join('')}</div>
          </div>
        </div>
      </div><div class="hours" hidden><span class="hours-label" id="hours-label">Hours</span><div class="track" role="tablist" aria-labelledby="hours-label"></div></div>
      <div class="center-scroll" tabindex="-1"><div class="pin" aria-hidden="true"><div class="pin-in"></div></div><div class="vspace"></div></div>`;
    this.head = el.querySelector('.center-head');
    this.titleEl = el.querySelector('.ch-title h1'); this.metaEl = el.querySelector('.ch-title .meta');
    this.sortKey = el.querySelector('.sort-key'); this.sortMenu = el.querySelector('.sort-menu');
    this.sortOpts = [...el.querySelectorAll('.sort-opt')];
    this.wireSort();
    this.hours = el.querySelector('.hours'); this.hourTrack = el.querySelector('.hours .track');
    this.wireHours();
    this.scroller = el.querySelector('.center-scroll');
    this.space = el.querySelector('.vspace');
    this.pin = el.querySelector('.pin'); this.pinIn = el.querySelector('.pin-in');
    this.nodes = new Map();                      // block key -> {el, sig}
    this.blocks = [];
    this.sections = []; this.missing = [];       // the resize observer can fire before the first index arrives
    this.scroller.addEventListener('scroll', () => this.paint(), { passive: true });
    new ResizeObserver(() => this.layout()).observe(this.scroller);
  }

  // Recompute what is shown, then the layout.
  render() {
    const app = this.app, s = app.s;
    this.state = app.roots.length ? app.index.state : 'noroots';
    if (WHOLE.has(this.state)) {
      this.head.hidden = true; this.hours.hidden = true; this.closeSort(false); this.sections = []; this.missing = [];
      this.layout();
      return;
    }
    const scoped = this.scoped = scopeRuns(app.runs, s, app.starred);
    const shown = filterRuns(scoped, s);
    this.sections = sections(shown, s);
    const missing = s.day === 'starred' ? scopeStars(app.starredList, app.byPath, s.fridge).filter(p => !app.byPath.has(p)) : [];
    this.missing = missing;
    // The fridge is said once: by this heading when the list has one (always the chosen one, also with 0 runs), else by
    // the section's heading, or on the rows of a section that mixes fridges (polish-09 F2). Counted before the Type and
    // Status filters, so that filtering doesn't move the columns.
    const fridges = s.fridge ? [s.fridge] : fridgeCounts(scoped).map(([f]) => f);
    const mixed = new Map(sections(scoped, s).map(sec => [sec.key, fridgeCounts(sec.runs).length > 1]));
    const oneHour = this.oneHour = this.sections.length === 1 && byHour(s);          // polish-08 R4: then no heading
    for (const sec of this.sections) {
      sec.showFridge = mixed.get(sec.key) || (oneHour && fridges.length > 1);
      sec.says = byHour(s) && fridges.length > 1 && !sec.showFridge ? sec.runs[0].fridge : null;
    }
    // The day as the left pane names it; its date is in the breadcrumb.
    const title = s.day === 'starred' ? 'Starred' : !s.day || s.day === 'all' ? 'All days' : dayLabel(s.day).name;
    const hidden = scoped.length !== shown.length ? ` · ${thin(shown.length)} shown` : '';
    this.head.hidden = false;
    this.titleEl.textContent = title;
    this.metaEl.textContent = `${thin(scoped.length)} run${scoped.length === 1 ? '' : 's'}${fridges.length === 1 ? ` · ${fridges[0]}` : ''}${hidden}`;
    // Grouped by hour (a day or a fridge), runs go by start time whatever the sort: the menu offers Newest first and
    // Oldest first, both "by start time", and Start time (the same as Newest first there) is left out.
    const hourly = byHour(s);
    let cur = SORTS.find(o => o.value === (s.sort || '')) || SORTS[0];
    if (hourly && cur.value === 'started') cur = SORTS[0];
    this.sortKey.querySelector('.sort-label').textContent = cur.label;
    this.sortKey.setAttribute('aria-label', `Sort: ${cur.label}${hourly ? ', by start time' : ''}`);
    this.sortOpts.forEach((o, i) => {
      const on = o.dataset.value === cur.value;
      o.classList.toggle('on', on);
      o.setAttribute('aria-selected', String(on));
      o.hidden = hourly && SORTS[i].value === 'started';
      o.querySelector('.sort-hint').textContent = hourly ? 'by start time' : SORTS[i].hint;
    });
    this.drawHours();
    this.layout();
  }

  layout() {
    const app = this.app, blocks = [];
    let y = 4;
    if (WHOLE.has(this.state)) {
      const r = app.rootInfo();
      blocks.push({ key: `state:${this.state}`, kind: 'state', y, h: STATE_H, label: `${this.state}|${r?.id}|${r?.name}|${r?.kind}` });
      y += STATE_H;
    } else if (this.state === 'scanning') {
      blocks.push({ key: 'scanning', kind: 'scanning', y, h: SCAN_H, label: `scan|${app.rootInfo()?.name}|${app.runs.length}` });
      y += SCAN_H + 8;
    } else if (this.state && !this.sections.length && !this.missing.length) {
      const h = this.scoped.length ? 120 : EMPTY_H;
      blocks.push({ key: 'empty', kind: 'empty', y, h, label: this.scoped.length ? 'filters' : emptyHtml(app, []) });
      y += h;
    }
    // One card for every group: headings and rows inside it, the card behind them (drawn first).
    const cardAt = blocks.length, cardY = y = Math.max(y, CARD_Y);
    let lastRow = null, folds = false;
    const head = b => { const lead = y === cardY ? LEAD : 0; blocks.push({ ...b, kind: 'section', y, h: SEC_H + lead, lead, label: `${b.name}|${b.meta}|${b.hourly}|${lead}` }); y += SEC_H + lead; };
    for (const sec of this.sections) {
      const n = sec.runs.length, hourly = 'hour' in sec;
      const name = hourly ? (sec.hour === null ? 'no start time' : `${String(sec.hour).padStart(2, '0')}:00`)
        : [sec.day, sec.fridge].filter(Boolean).join(' · ');
      const meta = `${thin(n)} run${n === 1 ? '' : 's'}${sec.says ? ` · ${sec.says}` : ''}` +
        (sec.samples.length ? ` · sample${sec.samples.length > 1 ? 's' : ''} ${sec.samples.join(', ')}` : '');
      if (!this.oneHour) head({ key: `sec:${sec.key}`, name, meta, hourly, hour: sec.hour });
      const its = items(sec, app.s, app.s.open);
      folds ||= its.some(it => it.kind === 'series');
      its.forEach((it, i) => {
        // `first`: at the card's top; `last`: the group's last row, no hairline under it (the next heading has its
        // own); `end`: the card's last.
        lastRow = { key: `row:${it.key}`, kind: 'row', y, h: ROW_H, item: it, fr: sec.showFridge, first: y === cardY, last: i === its.length - 1 };
        blocks.push(lastRow);
        y += ROW_H;
      });
    }
    if (this.missing.length) {
      const meta = `${this.missing.length} starred run${this.missing.length === 1 ? '' : 's'} not found`;
      head({ key: 'sec:missing', name: 'missing', meta });
      this.missing.forEach((p, i) => {
        lastRow = { key: `miss:${p}`, kind: 'missing', y, h: ROW_H, path: p, last: i === this.missing.length - 1 };
        blocks.push(lastRow);
        y += ROW_H;
      });
    }
    if (y > cardY) {
      if (lastRow) lastRow.end = true;
      blocks.splice(cardAt, 0, { key: 'card', kind: 'panel', y: cardY, h: y - cardY });
      y += 14;
    }
    this.blocks = blocks;
    this.space.style.height = `${y}px`;
    // The ID column is as wide as this list needs, the same on every row: for a fold's range, for the fridge.
    this.space.classList.toggle('folds', folds);
    this.space.classList.toggle('mixed', this.sections.some(sec => sec.showFridge));
    this.paint();
  }

  sig(b) {
    const app = this.app, rec = p => app.thumbs.get(p)?.at || 0;
    const runSig = r => [r.path, r.status, r.written, app.s.sel === r.path, app.starred.has(r.path), rec(r.path)].join('|');
    if (b.kind === 'row') {
      const it = b.item;
      return `${b.first}${b.last}${b.end}${b.fr}` + (it.kind === 'series' ? `S${it.open}${it.runs.map(runSig).join(',')}` : `R${it.child}${runSig(it.run)}`);
    }
    return b.kind === 'missing' ? `${b.path}|${b.last}|${b.end}` : b.label || b.kind;
  }

  html(b) {
    const app = this.app;
    if (b.kind === 'section') return secHead(b);
    if (b.kind === 'empty') return emptyHtml(app, this.scoped);
    if (b.kind === 'state') return stateHtml(app, this.state);
    if (b.kind === 'scanning') return scanHtml(app);
    if (b.kind === 'panel') return '';
    if (b.kind === 'row') return b.item.kind === 'series' ? seriesRow(app, b.item, b.fr) : runRow(app, b.item, b.fr);
    if (b.kind === 'missing') return missingRow(b.path);
    return '';
  }

  // Put the blocks in view (and about a screen ahead) into the DOM.
  paint() {
    const top = this.scroller.scrollTop, vh = this.scroller.clientHeight || 800;
    const lo = top - vh * 0.25, hi = top + vh * 2;
    const focusId = document.activeElement?.dataset?.fid;
    const keep = new Set();
    for (const b of this.blocks) {
      if (b.y + b.h < lo || b.y > hi) continue;
      keep.add(b.key);
      const sig = this.sig(b);
      let node = this.nodes.get(b.key);
      if (!node || node.sig !== sig) {
        const el = document.createElement('div');
        el.className = `blk blk-${b.kind}${b.first ? ' first' : ''}${b.last ? ' last' : ''}${b.end ? ' end' : ''}`;
        el.innerHTML = this.html(b);
        if (node) node.el.replaceWith(el); else this.space.appendChild(el);
        node = { el, sig };
        this.nodes.set(b.key, node);
        this.drawThumbs(el);
      }
      node.el.style.transform = `translateY(${b.y}px)`;
      node.el.style.height = `${b.h}px`;
    }
    for (const [key, node] of this.nodes) if (!keep.has(key)) { node.el.remove(); this.nodes.delete(key); }
    this.paintPin(top);
    // Keep DOM order = visual order, so Tab and screen readers go top to bottom.
    const order = this.blocks.filter(b => keep.has(b.key)).map(b => this.nodes.get(b.key).el);
    if (order.some((el, i) => this.space.children[i] !== el)) for (const el of order) this.space.appendChild(el);
    if (focusId && document.activeElement === document.body) {
      const again = this.space.querySelector(`[data-fid="${CSS.escape(focusId)}"]`);
      if (again) again.focus({ preventScroll: true });
    }
    this.app.thumbs.want(this.visiblePaths(lo, hi));
  }

  drawThumbs(el) {
    for (const well of el.querySelectorAll('[data-thumb]')) {
      const run = this.app.byPath.get(well.dataset.thumb), rec = this.app.thumbs.get(well.dataset.thumb);
      drawInto(well, rec?.thumb, run ? written(this.app, run) : null);
    }
  }

  // Run paths whose thumbnails the blocks between lo and hi show, top to bottom.
  visiblePaths(lo, hi) {
    const out = [];
    for (const b of this.blocks) {
      if (b.y + b.h < lo || b.y > hi) continue;
      const its = b.kind === 'row' ? [b.item] : [];
      for (const it of its) out.push(it.kind === 'series' ? it.latest.path : it.run.path);
    }
    return out;
  }

  // The heading of the group under the top edge, pinned there until the next heading pushes it up.
  paintPin(top) {
    const secs = this.blocks.filter(b => b.kind === 'section');
    let cur = null, next = null;
    for (const b of secs) { if (b.y + b.lead <= top) cur = b; else { next = b; break; } }
    this.raiseHour(cur || secs[0]);
    if (!cur) { this.pin.hidden = true; return; }
    this.pin.hidden = false;
    const html = secHead(cur);
    if (this.pinIn._html !== html) { this.pinIn.innerHTML = html; this.pinIn._html = html; }
    const push = next ? Math.min(0, next.y - top - PIN_H) : 0;
    this.pinIn.style.transform = `translateY(${push}px)`;
  }

  // ── the Hours bar (polish-09 H1) ────────────────────────────────────

  // One key per hour with runs, in the list's order; only with more than one.
  drawHours() {
    const secs = this.sections.filter(sec => (sec.hour ?? null) !== null), show = secs.length > 1;
    this.hours.hidden = !show;
    this.held = null;
    const html = !show ? '' : secs.map(({ hour, runs }) => {
      const tip = `${hourSpan(hour)} · ${thin(runs.length)} run${runs.length === 1 ? '' : 's'}`;
      return `<button type="button" class="tseg hkey" role="tab" aria-selected="false" tabindex="-1" data-hour="${hour}" data-fid="hour:${hour}" title="${tip}" aria-label="${tip}">` +
        `<span class="mono">${String(hour).padStart(2, '0')}</span><span class="count mono">${thin(runs.length)}</span></button>`;
    }).join('');
    if (this.hourTrack._html === html) return;
    const had = this.hourTrack.contains(document.activeElement) ? document.activeElement.dataset.fid : null;
    this.hourTrack.innerHTML = html; this.hourTrack._html = html; this.raised = null;
    if (had) this.hourTrack.querySelector(`[data-fid="${had}"]`)?.focus({ preventScroll: true });
  }

  // The hour in view: the one whose heading is at the top, or the one just clicked when the list ends before its
  // heading can get there.
  raiseHour(sec) {
    if (this.hours.hidden) return;
    if (this.held && Math.abs(this.scroller.scrollTop - this.held.top) > 1) this.held = null;
    const hour = this.held ? this.held.hour : sec?.hour, key = this.hourTrack.querySelector(`[data-hour="${hour}"]`);
    if (!key || this.raised === key) return;
    this.raised = key;
    for (const k of this.hourTrack.children) {
      k.classList.toggle('on', k === key); k.setAttribute('aria-selected', String(k === key)); k.tabIndex = k === key ? 0 : -1;
    }
    this.showKey(key);
  }

  showKey(key) {
    const t = this.hourTrack, l = key.offsetLeft - t.offsetLeft - 3, r = l + key.offsetWidth + 6;
    if (l < t.scrollLeft) t.scrollLeft = l; else if (r > t.scrollLeft + t.clientWidth) t.scrollLeft = r - t.clientWidth;
  }

  // That hour's heading to the top.
  scrollToHour(h) {
    const secs = this.blocks.filter(b => b.kind === 'section' && b.hourly), b = secs.find(x => x.hour === h);
    if (!b) return;
    this.scroller.scrollTop = b === secs[0] ? 0 : b.y;
    this.held = { hour: h, top: this.scroller.scrollTop };
    this.paint();
  }

  wireHours() {
    const t = this.hourTrack;
    t.addEventListener('click', e => { const k = e.target.closest('.hkey'); if (k) this.scrollToHour(+k.dataset.hour); });
    t.addEventListener('keydown', e => {
      const keys = [...t.children], i = keys.indexOf(document.activeElement);
      const to = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: keys.length - 1 }[e.key];
      if (i < 0 || to === undefined) return;                    // Enter and Space press the key
      e.preventDefault();
      const k = keys[Math.max(0, Math.min(keys.length - 1, to))];
      k.focus({ preventScroll: true }); this.showKey(k);
    });
    // A plain mouse wheel moves an overflowing track sideways.
    t.addEventListener('wheel', e => {
      if (t.scrollWidth <= t.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      e.preventDefault(); t.scrollLeft += e.deltaY;
    }, { passive: false });
  }

  scrollToTop() { this.scroller.scrollTop = 0; }

  // ── the sort menu (B8) ─────────────────────────────────────────────

  get sortIsOpen() { return !this.sortMenu.hidden; }

  openSort() {
    this.sortMenu.hidden = false;
    this.sortKey.setAttribute('aria-expanded', 'true');
    this.sortKey.classList.add('pressed');
    (this.visibleSorts().find(o => o.classList.contains('on')) || this.visibleSorts()[0]).focus();
  }

  visibleSorts() { return this.sortOpts.filter(o => !o.hidden); }

  closeSort(refocus = true) {
    if (!this.sortIsOpen) return;
    this.sortMenu.hidden = true;
    this.sortKey.setAttribute('aria-expanded', 'false');
    this.sortKey.classList.remove('pressed');
    if (refocus) this.sortKey.focus();
  }

  pickSort(opt) {
    this.closeSort();
    this.app.set({ sort: opt.dataset.value || null });
  }

  wireSort() {
    this.sortKey.addEventListener('click', () => (this.sortIsOpen ? this.closeSort() : this.openSort()));
    this.sortKey.addEventListener('keydown', e => {
      if (['Enter', ' ', 'ArrowDown'].includes(e.key)) { e.preventDefault(); e.stopPropagation(); this.openSort(); }
    });
    this.sortMenu.addEventListener('click', e => { const o = e.target.closest('.sort-opt'); if (o) this.pickSort(o); });
    this.sortMenu.addEventListener('keydown', e => {
      const opts = this.visibleSorts(), i = opts.indexOf(document.activeElement);
      e.stopPropagation();                              // S, Enter: not the page's shortcuts while the menu is open
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const n = opts.length, next = (i < 0 ? 0 : i + (e.key === 'ArrowDown' ? 1 : -1) + n) % n;
        opts[next].focus();
      } else if (e.key === 'Home' || e.key === 'End') {
        e.preventDefault(); opts[e.key === 'Home' ? 0 : opts.length - 1].focus();
      } else if ((e.key === 'Enter' || e.key === ' ') && i >= 0) {
        e.preventDefault(); this.pickSort(opts[i]);
      } else if (e.key === 'Escape') {
        e.preventDefault(); this.closeSort();
      } else if (e.key === 'Tab') {
        this.closeSort(false);
      }
    });
    document.addEventListener('pointerdown', e => {
      if (this.sortIsOpen && !e.target.closest('.sortbox')) this.closeSort(false);
    });
  }

  // Scroll the selected run's row into view, if it is not already (a reload, a shared link, Back).
  revealSelected() {
    const sel = this.app.s.sel;
    if (!sel) return;
    const has = it => it.kind === 'series' ? it.runs.some(r => r.path === sel) : it.run.path === sel;
    const rows = this.blocks.filter(b => b.kind === 'row' && has(b.item));
    const b = rows.find(r => r.item.kind !== 'series') || rows[0];
    if (!b) return;
    const top = this.scroller.scrollTop, vh = this.scroller.clientHeight;
    if (b.y >= top && b.y + b.h <= top + vh) return;
    // From its section heading when both fit on screen, else with a third of a screen above it.
    const head = this.blocks.filter(x => x.kind === 'section' && x.y <= b.y).pop();
    this.scroller.scrollTop = Math.max(0, head && b.y + b.h - head.y <= vh * 0.9 ? head.y : b.y - vh / 3);
    this.paint();
  }
}
