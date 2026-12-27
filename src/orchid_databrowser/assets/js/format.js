// Text for numbers, times, sizes and units. No DOM.

export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// A run's ID as shown: the number its folder's name starts with, without any text after it ("0003_He_Isw_ramp" -> "0003").
// A name without a number is shown whole.
export const shortId = id => /^\d+/.exec(id)?.[0] ?? String(id ?? '');

export function num(v) {
  if (v === null || v === undefined || !isFinite(v)) return '—';
  if (v === 0) return '0';
  const a = Math.abs(v);
  if (a >= 1e4 || a < 1e-3) return v.toExponential(2).replace(/\.?0+e/, 'e').replace('e+', 'e');      // 1e-6, 1.5e-7
  return String(+v.toPrecision(3));
}

// A range with an SI prefix chosen from the larger end: 4e9..8e9 Hz -> "4 … 8 GHz". " … ", not a dash, so that
// -5..5 mV doesn't read as a subtraction ("-5-5 mV").
const PREFIX = [[1e12, 'T'], [1e9, 'G'], [1e6, 'M'], [1e3, 'k']];
export function range(min, max, unit) {
  if (min === null || min === undefined) return unit ? esc(unit) : '';
  const big = Math.max(Math.abs(min), Math.abs(max ?? min));
  let f = 1, p = '';
  if (unit && !/^(k|M|G|T|m|u|µ|n|p)[A-Za-zΩ]/.test(unit)) for (const [k, s] of PREFIX) if (big >= k) { f = k; p = s; break; }
  const u = unit ? ` ${p}${unit}` : (p ? ` ×${f}` : '');
  return `${num(min / f)} … ${num((max ?? min) / f)}${esc(u)}`;
}

export function clock(iso) {
  // The run's own local time, as recorded ("2026-12-06T21:53:56-06:00" -> "21:53").
  return typeof iso === 'string' && iso.length >= 16 ? iso.slice(11, 16) : '—';
}

export function clockSeconds(iso) {
  return typeof iso === 'string' && iso.length >= 19 ? iso.slice(11, 19) : null;
}

export function stamp(iso) {
  return typeof iso === 'string' && iso.length >= 19 ? `${iso.slice(0, 10)} ${iso.slice(11, 19)}` : '—';
}

export function duration(s) {
  if (s === null || s === undefined || !isFinite(s)) return '—';
  if (s < 10) return `${s.toFixed(1)} s`;
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) { const m = Math.floor(s / 60), r = Math.round(s % 60); return r ? `${m} min ${r} s` : `${m} min`; }
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return m ? `${h} h ${m} min` : `${h} h`;
}

// A duration in at most 6 characters, for the run list's 44 px column: "1.7 s", "30 s", "12 min", "3.1 h".
export function took(s) {
  if (s === null || s === undefined || !isFinite(s)) return '—';
  if (s < 59.5) return duration(s);
  if (s < 3570) return `${Math.round(s / 60)} min`;
  return s < 359640 ? `${(s / 3600).toFixed(1)} h` : `${Math.round(s / 3600)} h`;
}

export function size(b) {
  if (b === null || b === undefined) return '—';
  if (b < 1000) return `${b} B`;
  if (b < 1e6) return `${Math.max(1, Math.round(b / 1e3))} kB`;
  if (b < 1e9) return `${+(b / 1e6).toPrecision(2)} MB`;
  return `${+(b / 1e9).toPrecision(2)} GB`;
}

export function pct(f) {
  return f === null || f === undefined ? '' : `${Math.round(f * 100)}%`;
}

export const STATUS_LABEL = { completed: 'Completed', stopped: 'Stopped', error: 'Error', running: 'Running', interrupted: 'Interrupted' };

// Fridges in Browse: muted on purpose, always beside the name. The server sends the open root's colours (colour.md's,
// and one kept for each other fridge).
let fridgeColours = {};
export const setFridgeColours = map => { fridgeColours = map || {}; };
export const fridgeColour = f => fridgeColours[f] || '#8E8E88';
