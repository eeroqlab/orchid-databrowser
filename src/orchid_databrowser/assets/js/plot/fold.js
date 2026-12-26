// A map's axis that goes there and back, both ways shown: the way there runs to the turning point in the middle and
// the way back runs away from it, mirrored, so the picture follows the sweep. Plotly has one linear axis for the two;
// its coordinate is the distance from the turn (negative on the way there), in log10 of the values on a log scale.
// A zoom is one range of values, shown on both ways, which then meet at the end of the range nearest the turn.
//
// `legs` say where points sit on an axis: a place v (map.js `places`) at s·v + o, seen between lo and hi. An axis that
// isn't folded has one leg, the places themselves.

import { fmtNum } from './model.js';

export const plain = way => [{ way, s: 1, o: 0, lo: -Infinity, hi: Infinity }];

// V: the places of the way there; e: their edges; range: the places shown, or null for all.
export function fold(V, e, range, log) {
  const v = V.filter(Number.isFinite), s = v.length < 2 || v.at(-1) >= v[0] ? 1 : -1;
  const lo = range ? Math.min(...range) : e.lo, hi = range ? Math.max(...range) : e.hi, turn = s > 0 ? hi : lo, w = hi - lo;
  return { s, turn, lo, hi, log, range: [-w, w], legs: [
    { way: 'forward', s, o: -s * turn, lo: -Infinity, hi: 0 }, { way: 'backward', s: -s, o: s * turn, lo: 0, hi: Infinity }] };
}

// The places of a range on the folded axis: those of the half it is in; from the turn on when it is in both.
export function unfold(f, range) {
  const lo = Math.min(...range), hi = Math.max(...range);
  const [near, far] = lo >= 0 ? [lo, hi] : hi <= 0 ? [-hi, -lo] : [0, Math.max(-lo, hi)];
  return [f.turn - f.s * far, f.turn - f.s * near].sort((a, b) => a - b);
}

// The folded axis's labels for `px` pixels, the same values on both halves; beside the turn, one label where two would
// touch. `which`: x or y.
export function foldTicks(f, px, which) {
  const half = px / 2, most = Math.max(1, half / (which === 'x' ? 56 : 34));
  const list = f.log ? logTicks(f.lo, f.hi, most) : linearTicks(f.lo, f.hi, most);
  const vals = [], text = [];
  for (const [v, t] of list) {
    const u = f.s * v - f.s * f.turn, gap = 2 * Math.abs(u) / (f.hi - f.lo || 1) * half;
    vals.push(u); text.push(t);
    if (gap >= (which === 'x' ? t.length * 6.8 + 8 : 16)) { vals.push(-u); text.push(t); }
  }
  return { ticks: { tickmode: 'array', tickvals: vals, ticktext: text, tickangle: 0 }, key: `${which}${f.lo},${f.hi}:${text.join()}` };
}

// A label as Plotly writes them on the other axes: 10k, 2M, 100μ.
const SI = [[1e9, 'B'], [1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, 'μ'], [1e-9, 'n'], [1e-12, 'p']];
function label(v, digits) {
  const a = Math.abs(v) * (1 + 1e-9), [k, prefix] = SI.find(([s]) => a >= s) || [1, ''];
  return a === 0 || (a >= 1e-3 && a < 1e4) || a >= 1e12 || a < 1e-12 ? fmtNum(v, digits) : fmtNum(v / k, digits) + prefix;
}

function linearTicks(lo, hi, most) {
  const out = ticksAt(lo, hi, most);
  return out.length > 1 ? out : ticksAt(lo, hi, 2 * most);             // one label doesn't make a scale
}

function ticksAt(lo, hi, most) {
  const raw = (hi - lo) / most, ten = 10 ** Math.floor(Math.log10(raw || 1)), step = [1, 2, 5, 10].find(k => k * ten >= raw * (1 - 1e-9)) * ten;
  const digits = Math.max(1, Math.min(8, Math.ceil(Math.log10(Math.max(Math.abs(lo), Math.abs(hi)) / step) + 1e-9) + 1)), out = [];
  for (let i = Math.ceil(lo / step - 1e-9); i <= Math.floor(hi / step + 1e-9); i++) out.push([i * step, label(i * step, digits)]);
  return out;
}

// lo and hi in log10: every k-th decade; over less than two, 1-2-5; else values evenly spaced.
function logTicks(lo, hi, most) {
  const inside = v => v >= lo - 1e-9 && v <= hi + 1e-9, tens = [];
  for (let k = Math.ceil(lo - 1e-9); inside(k); k++) tens.push(k);
  if (tens.length > 1) return tens.filter((k, i) => i % Math.ceil(tens.length / most) === 0).map(k => [k, label(10 ** k, 1)]);
  const fine = [];
  for (let k = Math.floor(lo); k <= hi; k++) for (const m of [1, 2, 5]) if (inside(k + Math.log10(m))) fine.push([k + Math.log10(m), label(m * 10 ** k, 1)]);
  return fine.length > 1 ? fine : linearTicks(10 ** lo, 10 ** hi, most).filter(([v]) => v > 0).map(([v, t]) => [Math.log10(v), t]);
}

// The line where the sweep turns, edged so that it shows on dark and light colours.
export const turnLine = which => [['#FBFBFA', 3], ['#181817', 1]].map(([color, width]) => ({ type: 'line', layer: 'above', line: { color, width },
  ...(which === 'x' ? { xref: 'x', yref: 'paper', x0: 0, x1: 0, y0: 0, y1: 1 } : { xref: 'paper', yref: 'y', x0: 0, x1: 1, y0: 0, y1: 0 }) }));

// Four directions by arrows, `y→ x←`, where their names in words are too long.
export const arrows = name => name.replaceAll(' forward', '→').replaceAll(' backward', '←').replace(',', '');

// `B (T) · forward` and `B (T) · backward`, each beside its half.
export const halfTitles = (which, title, font) => ['forward', 'backward'].map((way, k) => ({ text: `${title} · ${way}`, showarrow: false, font,
  ...(which === 'x' ? { xref: 'paper', yref: 'paper', x: 0.25 + 0.5 * k, y: 0, xanchor: 'center', yanchor: 'top', yshift: -20 }
    : { xref: 'paper', yref: 'paper', x: 0, y: 0.25 + 0.5 * k, xanchor: 'right', yanchor: 'middle', xshift: -42, textangle: -90 }) }));
