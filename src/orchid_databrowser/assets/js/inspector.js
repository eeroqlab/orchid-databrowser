// Right pane: the selected run: its name, the preview, the actions, the essentials, and the rest in the Details fold
// (polish-08 I1). Card fields come from the index at once; the rest (files, coordinate ranges of
// trailing dims, the preview record) from /api/run when a run is selected.

import { getJSON, postJSON } from './api.js';
import { clockSeconds, duration, esc, pct, range, shortId, size, stamp } from './format.js';
import { copyText } from './clip.js';
import { icons } from './icons.js';
import { drawInto } from './thumbs.js';

// `sweep · completed`, `sweep · stopped · 75% written`.
function stateText(run, w) {
  const part = run.status !== 'completed' && run.kind !== 'monitor' && w !== null && w !== undefined ? `${pct(w)} written` : '';
  return [run.kind, run.status, part].filter(Boolean).join(' · ');
}

// What a trace or image has per point: `freq 61 · 4 … 8 GHz`, `component: mag dB, phase deg`.
function dimText(d) {
  if (d.name === 'component' && d.labels) {
    const units = d.data_units || [];
    return `component: ${d.labels.map((l, i) => esc(l) + (units[i] ? ` ${esc(units[i])}` : '')).join(', ')}`;
  }
  const n = d.n ?? '';
  return `${esc(d.name)}${n !== '' ? ` ${n}` : ''}${d.min !== undefined && d.min !== null ? ` · ${range(d.min, d.max, d.unit)}` : (d.unit ? ` · ${esc(d.unit)}` : '')}`;
}

// One label/value row; `lines` are HTML, the ones after the first can be [text, class].
const kv = (label, lines, cls = '', tip = '') => `<div class="kv${cls ? ` ${cls}` : ''}"${tip ? ` title="${esc(tip)}"` : ''}><span class="k">${label}</span><span class="v mono">${
  lines.map(l => (Array.isArray(l) ? `<span class="${l[1]}">${l[0]}</span>` : `<span>${l}</span>`)).join('')}</span></div>`;

function axisRows(run, detail) {
  if (run.kind === 'monitor') {
    const n = detail?.count ?? run.count;
    // the events (count and parameters) are the events row, not here (follow-up 6)
    return n === null || n === undefined ? '' : kv('time', [`${n} samples`]);
  }
  return run.axes.map((a, i) => kv(`axis ${i}`, a.ctrls.map((c, k) =>
    `${esc(c.name)} ${range(c.min, c.max, c.unit)}${k === a.ctrls.length - 1 ? ` · ${a.n}` : ''}`), 'axis')).join('');
}

const readoutRows = readouts => readouts.map(r => kv('readout', [[r.name, r.unit].filter(Boolean).map(esc).join(' · '), ...r.dims.map(d => [dimText(d), 'dims'])])).join('');

// E7: a monitor run with events: `events  262 · Vgt, RF, Vsd, B` (the count and parameters, from events.yaml).
function eventsRow(run, detail) {
  if (run.kind !== 'monitor' || !run.events) return '';
  const n = detail?.event_count, names = detail?.event_params || [];
  if (n === undefined) return '';
  return kv('events', [`${n ?? '—'}${names.length ? ` · ${names.map(esc).join(', ')}` : ''}`], 'kv-events');
}

// Two values in one row under both their names, leaving out what the run doesn't have.
function pairRow(pairs, tip = '') {
  const have = pairs.filter(([, v]) => v);
  return have.length ? kv(have.map(p => p[0]).join(' · '), [have.map(p => esc(p[1])).join(' · ')], '', tip) : '';
}

// I1: is the Details fold open? Kept for every run and visit in this browser.
const DETAILS = 'orchid.details';
const detailsOpen = () => { try { return localStorage.getItem(DETAILS) === '1'; } catch { return false; } };
const keepDetails = open => { try { localStorage.setItem(DETAILS, open ? '1' : '0'); } catch { /* private window: this visit only */ } };

// I3: what the preview shows, as a badge inside it ("current · nA"; a derived preview gives its rule's text) and
// its data range for the tooltip ("current: -1.29 … 2.96 nA").
function previewText(rec, thumb) {
  const src = rec?.source;
  if (!src || !thumb) return null;
  const name = String(src.readout || '').split(/ · |, | \(/)[0];
  const badge = src.rule === 'scalar' ? name + (thumb.unit ? ` · ${thumb.unit}` : '') : src.readout;
  const span = thumb.min !== null && thumb.min !== undefined ? `${esc(name)}: ${range(thumb.min, thumb.max, thumb.unit)}` : '';
  return { badge, span };
}

// The path on one line, shortened in the middle: `design/data › …/bluefors/0008`. The end is always whole; a root's name
// too long for the pane is cut with an ellipsis.
function pathHtml(rootName, path) {
  const parts = String(path).split('/'), end = parts.length > 2 ? `…/${parts.slice(-2).join('/')}` : path;
  return `${rootName ? `<span class="p-root">${esc(rootName)}</span><span class="p-end">&nbsp;› ` : '<span class="p-end">'}${esc(end)}</span>`;
}

// I5: Python that opens this run, naming its readouts and axes: with zarro's open_vault when zarro reads it the
// same way (detail.plain), else with the Data Browser's own reader (old runs: grid order of old snake runs, the
// structure from procedure.yaml).
const ident = name => { const v = String(name).replace(/\W+/g, '_').replace(/^(\d)/, '_$1'); return v || 'data'; };
const pyStr = text => /["\n]|\\$/.test(text) ? JSON.stringify(text) : `r"${text}"`;
export function pythonSnippet(absPath, run, readouts, preview, plain = false) {
  const ro = r => {
    const comp = r.dims.find(d => d.name === 'component' && d.labels);
    const bits = [r.unit, comp && comp.labels.join('|'), ...r.dims.filter(d => d !== comp).map(d => d.name)].filter(Boolean);
    return r.name + (bits.length ? ` (${bits.join(', ')})` : '');
  };
  const axes = run.kind === 'monitor' ? 'time'
    : run.axes.map(a => a.ctrls.map(c => `${c.name} (${[c.unit, a.n].filter(v => v !== null && v !== undefined && v !== '').join(', ')})`).join(' = ')).join(', ');
  const pick = readouts.find(r => r.name === preview) || readouts[0];
  const comp = pick?.dims.find(d => d.name === 'component' && d.labels);
  const call = pick ? `run.to_xarray(${JSON.stringify(pick.name)}${comp ? `, component=${JSON.stringify(comp.labels[0])}` : ''})` : '';
  return [
    plain ? 'from zarro import open_vault' : 'from orchid_databrowser.runs import open_run',
    `run = ${plain ? 'open_vault' : 'open_run'}(${pyStr(absPath)})`,
    `# readouts: ${readouts.map(ro).join(', ') || '—'}`,
    `# axes: ${axes || '—'}`,
    ...(pick ? [`${ident(pick.name)} = ${call}  # xarray.DataArray; ${call.replace('to_xarray', 'read')} gives numpy`] : []),
    '',
  ].join('\n');
}

const MAC = /Mac/.test(navigator.platform || navigator.userAgent);
const REVEAL = MAC ? 'Reveal in Finder' : /Win/.test(navigator.platform || navigator.userAgent) ? 'Show in Explorer' : 'Show in file manager';
const COPIED_MS = 1500;


export class Inspector {
  constructor(el, app) {
    this.el = el; this.app = app; this.detail = null; this.detailFor = null; this.loading = null;
    this.copied = null;                          // the copy key showing its check: "copy" or "python"
    this.lastPath = null;
    this.open = detailsOpen();
    // Copying a selection of the shortened path gives the full one.
    el.addEventListener('copy', e => {
      const sel = getSelection(), cell = sel.rangeCount && !sel.isCollapsed ? el.querySelector('.path') : null;
      const abs = this.detailFor === app.s.sel ? this.detail?.abs_path : null;
      if (!cell || !abs || !cell.contains(sel.anchorNode) || !cell.contains(sel.focusNode)) return;
      e.preventDefault();
      e.clipboardData.setData('text/plain', abs);
    });
  }

  async load(path) {
    if (!path || this.detailFor === path || this.loading === path) return;
    this.loading = path;
    try {
      const d = await getJSON(`/api/run?root=${this.app.root}&path=${encodeURIComponent(path)}`);
      if (this.app.s.sel === path) { this.detail = d; this.detailFor = path; this.render(); }
    } catch { /* the run went away: the index poll will drop it */ }
    finally { if (this.loading === path) this.loading = null; }
  }

  render() {
    const app = this.app, path = app.s.sel, run = path ? app.byPath.get(path) : null;
    if (!run) {
      this.lastPath = null;
      this.el.innerHTML = `<div class="pane-body"><div class="well empty">Select a run to see it here.</div></div>`;
      return;
    }
    // A re-render (poll, preview arriving, copy check) keeps the pane's scroll and the focused key; a new run starts at the top.
    const same = path === this.lastPath;
    const top = same ? this.el.querySelector('.pane-body')?.scrollTop || 0 : 0;
    const fid = this.el.contains(document.activeElement) ? document.activeElement.dataset?.fid : null;
    if (!same) { this.copied = null; this.lastPath = path; }
    const detail = this.detailFor === path ? this.detail : null;
    if (!detail) this.load(path);
    const rec = app.thumbs.get(path) || detail?.preview || null;
    const w = run.written ?? rec?.written ?? null;
    const thumb = rec?.thumb ? { ...rec.thumb, source: rec.source?.readout } : null;
    const starOn = app.starred.has(path);
    const slice = thumb?.slices?.length ? `<span class="badge dark">${thumb.slices.map(s => `${esc(s.label)} = middle of ${s.n}`).join(', ')}</span>` : '';
    const pv = previewText(rec, thumb);
    const readouts = detail?.readouts || run.readouts, mode = run.settings?.write_mode || (run.kind === 'monitor' ? 'streaming' : '');
    const abs = detail?.abs_path || '';
    const rootName = app.rootInfo()?.name || '';
    const done = act => this.copied === act ? icons.check : '';
    const starTip = starOn ? 'Unstar run' : 'Star run';
    // I2: an icon key with its short name under it (the button carries the full name).
    const key = (act, label, tip, icon, more = '') => `<span class="akey"><button type="button" class="key icon" data-act="${act}" data-fid="insp:${act}" title="${tip}" aria-label="${tip}"${more}>${icon}</button><span class="ak-name" aria-hidden="true">${label}</span></span>`;
    this.el.innerHTML = `<div class="pane-body insp">
      <div class="insp-head">
        <div class="insp-title"><span class="big mono"${shortId(run.id) === run.id ? '' : ` title="${esc(run.id)}"`}>${esc(shortId(run.id))}</span><span class="pname" title="${esc(run.name)}">${esc(run.name)}</span><span class="muted">${esc(stateText(run, w))}</span></div>
      </div>
      <div class="well preview thumb" data-thumb="${esc(path)}" role="img" aria-label="Preview${pv ? `: ${esc(pv.badge)}` : ''}"${pv?.span ? ` title="${pv.span}"` : ''}>${slice}${pv ? `<span class="badge dark ro-badge">${esc(pv.badge)}</span>` : ''}${thumb ? '' : '<span class="muted wait">preview…</span>'}</div>
      <div class="actions">
        <button type="button" class="key go" data-act="open" data-fid="insp:open" title="Open in Plot (Enter)">${icons.plot}<span>Open in Plot</span></button>
        ${key('star', starOn ? 'Unstar' : 'Star', starTip, starOn ? icons.starFilled : icons.star, ` data-path="${esc(path)}" aria-pressed="${starOn}"`)}
        ${key('copy', 'Copy', 'Copy path', done('copy') || icons.copy)}
        ${key('python', 'Python', 'Copy Python to open this run', done('python') || icons.code, detail ? '' : ' disabled')}
        ${detail && detail.can_reveal ? key('reveal', 'Folder', REVEAL, icons.reveal) : ''}
      </div>
      <div class="kvs essentials">${axisRows(run, detail)}${readoutRows(readouts)}${eventsRow(run, detail)}
        ${pairRow([['started', clockSeconds(run.started)], ['took', run.dur === null || run.dur === undefined ? '' : duration(run.dur)]], run.started ? stamp(run.started) : '')}
        ${pairRow([['sample', run.sample], ['operator', run.operator]])}</div>
      <button type="button" class="details-key" data-act="details" data-fid="insp:details" aria-expanded="${this.open}" aria-controls="insp-details">
        <span class="chev${this.open ? ' open' : ''}">${icons.chevron}</span>Details<span class="details-hint">path, size, write mode, files</span></button>
      <div class="kvs" id="insp-details"${this.open ? '' : ' hidden'}>
        <div class="kv"><span class="k">path</span><span class="v mono path"${abs ? ` title="${esc(abs)}"` : ''}>${pathHtml(rootName, run.path)}</span></div>
        ${rec?.size === null || rec?.size === undefined ? '' : kv('size', [size(rec.size)])}
        ${mode ? kv('write mode', [esc(mode)]) : ''}
        ${detail?.files.length ? kv('files', [esc(detail.files.join(', '))], 'files') : ''}
      </div></div>`;
    if (top) this.el.querySelector('.pane-body').scrollTop = top;
    if (fid) this.el.querySelector(`[data-fid="${CSS.escape(fid)}"]`)?.focus({ preventScroll: true });
    const well = this.el.querySelector('.preview');
    drawInto(well, thumb, w);
    if (!rec) app.thumbs.want([path, ...app.thumbs._want]);
  }

  async action(act, app) {
    const path = app.s.sel;
    if (!path) return;
    if (act === 'details') { this.open = !this.open; keepDetails(this.open); this.render(); }
    else if (act === 'open') app.open(path);
    else if (act === 'copy' || act === 'python') {
      const d = this.detailFor === path ? this.detail : null;
      if (!d) return;
      const preview = String(app.thumbs.get(path)?.source?.readout || '').split(/ · |, | \(/)[0];
      const text = act === 'copy' ? d.abs_path : pythonSnippet(d.abs_path, app.byPath.get(path) || d, d.readouts, preview, d.plain === true);
      if (!await copyText(text)) { app.toast("Couldn't copy: the browser blocked the clipboard"); return; }
      app.toast('Copied');
      this.copied = act; this.render();
      clearTimeout(this._copiedTimer);
      this._copiedTimer = setTimeout(() => { this.copied = null; this.render(); }, COPIED_MS);
    } else if (act === 'reveal') {
      try { await postJSON('/api/reveal', { root: app.root, path }); } catch { app.toast('Could not reveal the folder'); }
    }
  }
}
