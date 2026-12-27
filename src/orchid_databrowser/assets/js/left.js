// Left pane (polish-07): the root card and its menu (switch, Add root…, Remove with Undo), Starred and All days,
// the fridge card and its menu (polish-09: the fridge everything follows), the days list (Today, Yesterday, weekdays,
// then dates), the Go to date popover, and the Show tracks (Type, Status) at the bottom.
//
// The pane is built once. Each part is redrawn only when its markup changes, so hover, the open menus, the add
// panel and the days list's scroll survive the 3 s poll.

import { AddRoot } from './addroot.js';
import { esc, fridgeColour, STATUS_LABEL } from './format.js';
import { icons } from './icons.js';
import { addDays, counts, dayLabel, earlierText, fridgeList, localToday, monthGrid, scopeDays, scopeRuns, scopeStars, STATUSES, thin } from './model.js';

const PAGE = 14;                                 // days drawn at first, and added each time the list reaches its end
const FILTER_FROM = 9;                           // fridges from which their menu has a filter field
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const isDay = d => /^\d{4}-\d{2}-\d{2}$/.test(d || '');
const selbar = '<span class="selbar" aria-hidden="true"></span>';
const plural = (n, w) => `${thin(n)} ${w}${n === 1 ? '' : 's'}`;

// Set innerHTML only when it changed (keeps hover, focus and scroll through the poll); a focused control inside
// gets the focus back on its new self (by data-fid), so arrows and Enter in the tree keep their place.
function put(el, html) {
  if (el._html === html) return false;
  const a = document.activeElement, fid = a && el.contains(a) ? a.dataset?.fid : null;
  el.innerHTML = html; el._html = html;
  if (fid) el.querySelector(`[data-fid="${CSS.escape(fid)}"]`)?.focus({ preventScroll: true });
  return true;
}

export class Left {
  constructor(el, app) {
    this.el = el; this.app = app;
    el.innerHTML = `
      <div class="lp">
        <div class="lp-top">
          <div class="cards"><div class="rootbox">
            <button type="button" class="root-card" data-fid="root-card" aria-haspopup="menu" aria-expanded="false" aria-controls="root-menu">
              <span class="rc-tile"></span><span class="rc-text"><span class="rc-name mono"></span><span class="rc-sub"></span></span>
              <span class="rc-chev">${icons.upDown}</span>
            </button>
            <div class="root-pop" hidden>
              <div class="rm-list" id="root-menu" role="menu" aria-label="Data roots"></div>
              <div class="add-host"></div>
            </div>
          </div>
          <div class="fridge-card" role="button" tabindex="0" data-fid="fridge-card" aria-haspopup="listbox" aria-expanded="false" hidden></div></div>
          <div class="places" role="group" aria-label="Places"></div>
          <div class="days-head" hidden>
            <h2 class="label" id="days-label">Days</h2>
            <button type="button" class="key goto" data-act="goto" data-fid="goto" aria-haspopup="dialog" aria-expanded="false">${icons.calendarSmall}Go to date</button>
          </div>
        </div>
        <div class="lp-days"><div class="day-list" role="listbox" aria-labelledby="days-label"></div><div class="days-more"></div></div>
        <div class="lp-show"></div>
      </div>
      <div class="lp-toast" role="status" aria-live="polite" hidden></div>`;
    const q = sel => el.querySelector(sel);
    this.card = q('.root-card'); this.pop = q('.root-pop'); this.list = q('.rm-list');
    this.fridgeCard = q('.fridge-card'); this.fp = null;
    this.places = q('.places'); this.daysHead = q('.days-head'); this.gotoKey = q('.goto');
    this.scroll = q('.lp-days'); this.dayList = q('.day-list'); this.more = q('.days-more');
    this.show = q('.lp-show'); this.toast = q('.lp-toast');
    this.adder = new AddRoot(q('.add-host'), res => app.rootAdded(res), { onToggle: (open, refocus) => this.addToggled(open, refocus) });
    this.forRoot = undefined; this.limit = PAGE; this.gp = null;

    el.addEventListener('click', e => this.click(e));
    el.addEventListener('keydown', e => this.key(e));
    this.scroll.addEventListener('scroll', () => {
      const sc = this.scroll;
      if (this.hasMore() && sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 48) this.loadMore();
    }, { passive: true });
    document.addEventListener('pointerdown', e => {
      if (!this.pop.hidden && !e.target.closest('.rootbox')) this.closeMenu(false);
      if (this.gp && !this.gp.contains(e.target) && !this.gotoKey.contains(e.target)) this.closeGoto(false);
      if (this.fp && !this.fp.contains(e.target) && !this.fridgeCard.contains(e.target)) this.closeFridges(false);
    });
    window.addEventListener('resize', () => { this.closeGoto(false); this.closeFridges(false); });
  }

  syncRoot() {
    const root = this.app.root;
    if (this.forRoot === root) return;
    this.forRoot = root; this.limit = PAGE;
    this.closeGoto(false); this.closeFridges(false);
  }

  // The days of the fridge in scope.
  get days() { return scopeDays(this.app.index.days, this.app.s.fridge); }

  hasMore() { return this.days.length > this.limit; }
  loadMore() { this.limit += PAGE; this.render(); }

  // ── drawing ─────────────────────────────────────────────────────────

  render() {
    const app = this.app, s = app.s, days = this.days;
    this.syncRoot();
    const at = days.findIndex(d => d.day === s.day);
    if (at >= this.limit) this.limit = Math.ceil((at + 1) / PAGE) * PAGE;

    this.renderCard();
    this.renderFridge();
    put(this.list, app.roots.map(r => this.rootItem(r)).join('') +
      `<div class="rm-item rm-add" role="menuitem" tabindex="-1" data-act="add" data-fid="add-root"${this.adder.isOpen ? ' hidden' : ''}>` +
      `${icons.plus}<span class="rm-name">Add root…</span></div>`);

    if (!app.root) { put(this.places, ''); this.daysHead.hidden = true; put(this.dayList, ''); put(this.more, ''); put(this.show, ''); return; }
    const place = (day, icon, label, n) => {
      const on = s.day === day;
      return `<button type="button" class="tree-row place${on ? ' selected' : ''}" data-act="day" data-day="${day}" data-fid="day:${day}" ` +
        `aria-pressed="${on}">${selbar}${icon}<span class="tr-name">${label}</span><span class="count mono">${thin(n)}</span></button>`;
    };
    put(this.places, place('starred', icons.star, 'Starred', scopeStars(app.starredList, app.byPath, s.fridge).length)
      + place('all', icons.calendar, 'All days', scopeRuns(app.runs, { day: 'all', fridge: s.fridge }).length));

    // B2: Days and Show only while the open root lists runs (not offline, missing, empty or still at 0).
    const any = app.runs.length > 0;
    this.daysHead.hidden = !any;
    put(this.dayList, any ? this.daysHtml() : '');
    const later = days.slice(this.limit).map(d => d.day).filter(isDay);
    put(this.more, any && this.hasMore()
      ? `<button type="button" class="earlier" data-act="more" data-fid="more-days">Earlier: ${later.length ? earlierText(later[0], later[later.length - 1]) : '…'} ↓</button>` : '');
    put(this.show, any ? this.showHtml() : '');
    if (this.gp) this.drawGoto();
  }

  renderCard() {
    const app = this.app, r = app.rootInfo(), n = app.roots.length;
    let tile, name, sub, tip, label;
    if (!r) {
      tile = icons.folder; name = 'No data root'; sub = 'Add one to start'; tip = ''; label = 'Data roots: none. Add root';
    } else {
      const nas = r.kind === 'nas', off = nas && !r.reachable, kind = nas ? (r.reachable ? 'NAS' : 'offline') : 'local';
      tile = nas ? icons.server : icons.drive; name = esc(r.name);
      sub = `${nas ? `<span class="dot ${off ? 'off' : 'ok'}" aria-hidden="true"></span>` : ''}<span>${kind} · ${n} root${n === 1 ? '' : 's'}</span>`;
      tip = r.path + (off ? '\nNot mounted' : '');
      label = `Data root: ${r.name}, ${kind}. ${n} root${n === 1 ? '' : 's'}`;
      this.card.classList.toggle('off', off);
    }
    const html = `${tile}|${name}|${sub}`;
    if (this.card._html !== html) {
      this.card._html = html;
      this.card.querySelector('.rc-tile').innerHTML = tile;
      this.card.querySelector('.rc-name').innerHTML = name;
      this.card.querySelector('.rc-sub').innerHTML = sub;
    }
    this.card.title = tip;
    this.card.setAttribute('aria-label', label);
  }

  // R2 in the menu: icon, name, kind (with the status dot for a NAS), ✓ for the open one, Remove on hover.
  rootItem(r) {
    const cur = r.id === this.app.root, nas = r.kind === 'nas', off = nas && !r.reachable;
    const kind = nas ? (r.reachable ? 'NAS' : 'offline') : 'local';
    const dot = nas ? `<span class="dot ${r.reachable ? 'ok' : 'off'}" aria-hidden="true"></span>` : '';
    return `<div class="rm-item${off ? ' off' : ''}" role="menuitemradio" aria-checked="${cur}" tabindex="-1" data-act="root" ` +
      `data-root="${esc(r.id)}" data-fid="root:${esc(r.id)}" title="${esc(r.path)}${off ? '&#10;Not mounted' : ''}" ` +
      `aria-label="${esc(r.name)}, ${kind}" aria-keyshortcuts="Delete">` +
      `<span class="rm-ic">${nas ? icons.server : icons.drive}</span><span class="rm-name mono">${esc(r.name)}</span>` +
      `<span class="rm-kind">${dot}${kind}</span><span class="rm-tick">${cur ? icons.check : ''}</span>` +
      `<button type="button" class="rm-x" tabindex="-1" data-act="forget" data-root="${esc(r.id)}" ` +
      `title="Remove from this list. The folder is not touched." aria-label="Remove ${esc(r.name)}">Remove</button></div>`;
  }

  daysHtml() {
    const s = this.app.s, today = localToday(), days = this.days.slice(0, this.limit);
    // The one item Tab lands on: the chosen day, else the first.
    const tabDay = days.some(d => d.day === s.day) ? s.day : days[0]?.day;
    return days.map(d => {
      const { name, date } = dayLabel(d.day, today), sel = s.day === d.day;
      return `<div class="day${sel ? ' selected' : ''}" role="option" aria-selected="${sel}" tabindex="${d.day === tabDay ? 0 : -1}" data-act="day" ` +
        `data-day="${esc(d.day)}" data-fid="day:${esc(d.day)}" aria-label="${esc(name)}${date ? ' ' + date : ''}, ${plural(d.count, 'run')}">${selbar}` +
        `<span class="day-name">${esc(name)}</span><span class="day-date mono">${esc(date)}</span><span class="count mono">${thin(d.count)}</span></div>`;
    }).join('');
  }

  showHtml() {
    const app = this.app, s = app.s;
    const c = counts(scopeRuns(app.runs, s, app.starred), s);
    const seg = (group, value, inner, label, title = '') => {
      const on = (s[group] || 'all') === value;
      return `<button type="button" class="tseg${on ? ' on' : ''}" role="radio" aria-checked="${on}" tabindex="${on ? 0 : -1}" ` +
        `data-act="${group}" data-value="${value}" data-fid="${group}:${value}" aria-label="${label}"${title ? ` title="${title}"` : ''}>${inner}</button>`;
    };
    const n = v => `<span class="count mono">${thin(v ?? 0)}</span>`;
    const types = seg('type', 'all', `All${n(c.type.all)}`, `All types, ${plural(c.type.all, 'run')}`) +
      seg('type', 'sweep', `Sweep${n(c.type.sweep)}`, `Sweep, ${plural(c.type.sweep ?? 0, 'run')}`) +
      seg('type', 'monitor', `Monitor${n(c.type.monitor)}`, `Monitor, ${plural(c.type.monitor ?? 0, 'run')}`);
    const present = new Set(app.runs.map(r => r.status));
    const statuses = seg('status', 'all', 'All', `All statuses, ${plural(c.status.all, 'run')}`) + STATUSES
      .filter(st => ['completed', 'stopped', 'error'].includes(st) || present.has(st))
      .map(st => {                                 // polish-08 L2: the first is named in the track, the rest on hover
        const named = `${STATUS_LABEL[st]} ${thin(c.status[st] ?? 0)}`, done = st === 'completed';
        return seg('status', st, `<span class="sdot s-${st}"></span>${done ? 'Done' : ''}${n(c.status[st])}`,
          done ? `Done ${thin(c.status[st] ?? 0)}` : named, named);
      }).join('');
    const note = app.index.note ? `<p class="note warn">${esc(app.index.note)}</p>` : '';
    return `<h2 class="label" id="show-label">Show</h2>
      <div class="track" role="radiogroup" aria-label="Type">${types}</div>
      <div class="track" role="radiogroup" aria-label="Status">${statuses}</div>${note}`;
  }

  // ── the fridge card and its menu (polish-09 F1) ─────────────────────

  // Snowflake and name of a fridge; two dots for All fridges (null).
  fridgeName(f) {
    if (f) return `<span class="fr-ic" style="color:${fridgeColour(f)}">${icons.fridge}</span><span class="fc-name">${esc(f)}</span>`;
    const dots = this.fridges.slice(0, 2).map(x => `<i style="background:${fridgeColour(x.fridge)}"></i>`).join('');
    return `<span class="fr-ic fr-dots">${dots}</span><span class="fc-name">All fridges</span>`;
  }

  renderFridge() {
    const app = this.app, f = app.s.fridge;
    this.fridges = fridgeList(app.runs);
    this.fridgeCard.hidden = !app.runs.length;
    if (this.fridgeCard.hidden) { this.closeFridges(false); return; }
    const n = plural(f ? this.fridges.find(x => x.fridge === f)?.count || 0 : app.runs.length, 'run');
    put(this.fridgeCard, `${this.fridgeName(f)}<span class="fc-count mono">${n}</span><span class="rc-chev">${icons.upDown}</span>`);
    this.fridgeCard.title = f || 'All fridges';
    this.fridgeCard.setAttribute('aria-label', `Fridge: ${f || 'All fridges'}, ${n}`);
    if (this.fp) this.drawFridges();
  }

  // The menu hangs from the page, not the pane, so that long names can make it wider than the pane. The focus stays
  // on the filter field (or the list without one); `fpAt` is the fridge the keys are on, null for All fridges.
  openFridges() {
    if (this.fp || this.fridgeCard.hidden) return;
    this.closeMenu(false); this.closeGoto(false);
    const fp = this.fp = document.createElement('div'), r = this.fridgeCard.getBoundingClientRect();
    fp.className = 'fridge-pop';
    fp.style.cssText = `left:${r.left + scrollX}px;top:${r.bottom + 6 + scrollY}px;min-width:${r.width}px;max-height:${Math.max(200, innerHeight - r.bottom - 22)}px`;
    this.fpFilter = this.fridges.length >= FILTER_FROM;
    fp.innerHTML = (this.fpFilter ? `<div class="fp-field">${icons.search}<input type="text" class="fp-input" role="combobox" aria-expanded="true" aria-controls="fridge-list" aria-label="Filter fridges" placeholder="Filter" autocomplete="off" spellcheck="false"></div>` : '') +
      '<div class="fp-list" id="fridge-list" role="listbox" aria-label="Fridge" tabindex="-1"></div><p class="fp-match" role="status" hidden></p>';
    document.body.append(fp);
    this.fpQuery = ''; this.fpAt = this.app.s.fridge; this.fpTyped = '';
    fp.addEventListener('click', e => { const o = e.target.closest('.fp-opt'); if (o) this.pickFridge(o.dataset.fridge || null); });
    fp.addEventListener('keydown', e => this.fridgeKey(e));
    fp.querySelector('.fp-input')?.addEventListener('input', e => {
      this.fpQuery = e.target.value.trim().toLowerCase();
      this.fpAt = this.fpQuery ? this.fpShown()[0]?.fridge ?? null : this.app.s.fridge;      // Enter takes the first match
      this.drawFridges();
    });
    this.fridgeCard.setAttribute('aria-expanded', 'true');
    this.fridgeCard.classList.add('open');
    this.drawFridges();
    fp.style.width = `${Math.ceil(fp.getBoundingClientRect().width)}px`;      // filtering doesn't change the width
    fp.querySelector(this.fpFilter ? '.fp-input' : '.fp-list').focus({ preventScroll: true });
  }

  closeFridges(refocus = true) {
    if (!this.fp) return;
    this.fp.remove(); this.fp = null;
    this.fridgeCard.setAttribute('aria-expanded', 'false');
    this.fridgeCard.classList.remove('open');
    if (refocus) this.fridgeCard.focus({ preventScroll: true });
  }

  fpShown() { return this.fridges.filter(f => f.fridge.toLowerCase().includes(this.fpQuery)); }

  drawFridges() {
    const cur = this.app.s.fridge, shown = this.fpShown(), all = this.fridges.length;
    const opt = (f, n, i) => `<div class="fp-opt${f === this.fpAt ? ' at' : ''}" role="option" id="fridge-opt-${i}" aria-selected="${f === cur}" data-fridge="${esc(f || '')}" title="${esc(f || 'All fridges')}">` +
      `${this.fridgeName(f)}<span class="count mono">${thin(n)}</span><span class="rm-tick">${f === cur ? icons.check : ''}</span></div>`;
    const list = this.fp.querySelector('.fp-list'), match = this.fp.querySelector('.fp-match');
    put(list, opt(null, this.app.runs.length, 0) + '<div class="fp-line" role="presentation"></div>' + shown.map((f, i) => opt(f.fridge, f.count, i + 1)).join(''));
    match.hidden = !this.fpQuery;
    match.textContent = `${shown.length} of ${all} fridges match`;
    const at = list.querySelector('.at');
    (this.fpFilter ? this.fp.querySelector('.fp-input') : list).setAttribute('aria-activedescendant', at?.id || '');
    at?.scrollIntoView({ block: 'nearest' });
  }

  pickFridge(f) { this.closeFridges(); this.app.setFridge(f); }

  fridgeKey(e) {
    e.stopPropagation();
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const its = [null, ...this.fpShown().map(f => f.fridge)], i = its.indexOf(this.fpAt);
    if (e.key === 'Escape') { e.preventDefault(); this.closeFridges(); }
    else if (e.key === 'Tab') { e.preventDefault(); this.closeFridges(); }
    else if (e.key === 'Enter') { e.preventDefault(); if (i >= 0) this.pickFridge(this.fpAt); }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      this.fpAt = its[(Math.max(i, 0) + (e.key === 'ArrowDown' ? 1 : -1) + its.length) % its.length];
      this.drawFridges();
    } else if (!this.fpFilter && e.key.length === 1) {              // typing jumps to a name that starts so
      e.preventDefault();
      clearTimeout(this.fpTimer); this.fpTimer = setTimeout(() => { this.fpTyped = ''; }, 800);
      this.fpTyped += e.key.toLowerCase();
      const to = [...this.fridges.map(f => f.fridge), null].find(f => (f || 'All fridges').toLowerCase().startsWith(this.fpTyped));
      if (to !== undefined) { this.fpAt = to; this.drawFridges(); }
    }
  }

  // ── the root menu (L1) ──────────────────────────────────────────────

  get menuOpen() { return !this.pop.hidden; }

  openMenu(focus = true) {
    this.closeFridges(false);
    this.pop.hidden = false;
    this.card.setAttribute('aria-expanded', 'true');
    this.card.classList.add('pressed');
    if (focus) (this.list.querySelector('[aria-checked="true"]') || this.items()[0])?.focus();
  }

  closeMenu(refocus = true) {
    if (!this.menuOpen) return;
    if (this.adder.isOpen) this.adder.close(false);
    this.pop.hidden = true;
    this.card.setAttribute('aria-expanded', 'false');
    this.card.classList.remove('pressed');
    if (refocus) this.card.focus();
  }

  items() { return [...this.list.querySelectorAll('.rm-item:not([hidden])')]; }

  openAdd() { this.openMenu(false); this.adder.open(); }

  addToggled(open, refocus) {
    const add = this.list.querySelector('.rm-add');
    if (add) add.hidden = open;
    this.list._html = null;                       // the next render redraws the item as it now is
    if (!open && refocus) this.list.querySelector('.rm-add')?.focus();
  }

  focusCard() { this.card.focus({ preventScroll: true }); }

  // ── the days (L3; flat, polish-09 F3) ──────────────────────────────────────────────

  dayItems() { return [...this.dayList.querySelectorAll('[role="option"]')]; }

  focusItem(el) {
    if (!el) return;
    for (const t of this.dayItems()) t.tabIndex = t === el ? 0 : -1;
    el.focus();
  }

  // Go to a day: draw down to it, choose it, and bring it into view. A day without runs on the chosen fridge isn't in
  // the list; the center then says so.
  goToDay(day) {
    const i = this.days.findIndex(d => d.day === day);
    if (i >= this.limit) this.limit = Math.ceil((i + 1) / PAGE) * PAGE;
    this.app.set({ day });
    const item = this.dayList.querySelector(`.day[data-day="${CSS.escape(day)}"]`);
    item?.scrollIntoView({ block: 'nearest' });
    return item;
  }

  // ── Go to date (L4) ─────────────────────────────────────────────────

  openGoto() {
    const days = this.app.index.days.map(d => d.day).filter(isDay);
    if (!days.length) return;
    const s = this.app.s;
    this.gpMonth = (isDay(s.day) ? s.day : days[0]).slice(0, 7);
    this.gp = document.createElement('div');
    this.gp.className = 'goto-pop';
    this.gp.setAttribute('role', 'dialog');
    this.gp.setAttribute('aria-label', 'Go to date');
    document.body.append(this.gp);
    this.gp.addEventListener('click', e => this.gotoClick(e));
    this.gp.addEventListener('keydown', e => this.gotoKeyDown(e));
    this.gotoKey.setAttribute('aria-expanded', 'true');
    this.gotoKey.classList.add('pressed');
    this.scroll.classList.add('under-goto');       // polish-08 L3: no chosen row showing around the popover's top corners
    this.drawGoto();
    this.placeGoto();
    (this.gp.querySelector('.gp-day.chosen:not(:disabled)') || this.gp.querySelector('.gp-day:not(:disabled)'))?.focus();
  }

  // The popover fits inside the left pane, as the root menu does: the pane's content width (its padding left free,
  // so it never covers the pane's edge), from the pane's left, under the Go to date key. The cells shrink with it.
  placeGoto() {
    if (!this.gp) return;
    const pane = this.el.closest('.pane') || this.el, pr = pane.getBoundingClientRect(), r = this.gotoKey.getBoundingClientRect();
    const lp = this.el.querySelector('.lp'), inset = lp ? parseFloat(getComputedStyle(lp).paddingLeft) || 14 : 14;
    const w = Math.max(0, pr.width - 2 * inset);
    this.gp.style.width = `${w}px`;
    this.gp.style.left = `${pr.left + inset + scrollX}px`;
    this.gp.style.top = `${r.bottom + 6 + scrollY}px`;
  }

  closeGoto(refocus = true) {
    if (!this.gp) return;
    this.gp.remove(); this.gp = null;
    this.scroll.classList.remove('under-goto');
    this.gotoKey.setAttribute('aria-expanded', 'false');
    this.gotoKey.classList.remove('pressed');
    if (refocus) this.gotoKey.focus();
  }

  drawGoto() {
    const app = this.app, month = this.gpMonth, today = localToday();
    // Every day with runs can be picked; only the ones with runs on the chosen fridge are shaded (polish-09 F2, F4).
    const runs = new Map(app.index.days.filter(d => isDay(d.day)).map(d => [d.day, d.count]));
    const mine = new Map(this.days.map(d => [d.day, d.count])), f = app.s.fridge;
    const all = [...runs.keys()].sort();
    const first = all[0].slice(0, 7), last = all[all.length - 1].slice(0, 7);
    const cells = monthGrid(month);
    const max = Math.max(0, ...cells.filter(c => c.inMonth).map(c => mine.get(c.day) || 0));
    const [y, m] = month.split('-').map(Number);
    let grid = '';
    for (const c of cells) {
      if (!c.inMonth) { grid += '<span class="gp-blank"></span>'; continue; }
      const total = runs.get(c.day) || 0, n = mine.get(c.day) || 0, a = n && max ? 0.12 + 0.88 * n / max : 0;
      const cls = `gp-day${c.day === app.s.day ? ' chosen' : ''}${c.day === today ? ' today' : ''}`;
      const tip = `${c.day} · ${n ? plural(n, 'run') : total ? `no ${esc(f)} runs, ${thin(total)} on other fridges` : 'no runs'}`;
      grid += `<button type="button" class="${cls}" data-day="${c.day}" title="${tip}" aria-label="${tip}"${total ? '' : ' disabled'}` +
        `${a ? ` style="background:rgba(201,201,195,${a.toFixed(3)})"` : ''}>${+c.day.slice(8)}</button>`;
    }
    const focused = document.activeElement?.closest?.('.goto-pop') ? document.activeElement.dataset.day || document.activeElement.dataset.m : null;
    this.gp.innerHTML = `<div class="gp-head">
        <button type="button" class="gp-nav" data-m="-1" aria-label="Previous month"${month <= first ? ' disabled' : ''}>${icons.monthPrev}</button>
        <span class="gp-month" aria-live="polite">${MONTHS[m - 1]} ${y}</span>
        <button type="button" class="gp-nav" data-m="1" aria-label="Next month"${month >= last ? ' disabled' : ''}>${icons.monthNext}</button></div>
      <div class="gp-week" aria-hidden="true">${['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].map(w => `<span>${w}</span>`).join('')}</div>
      <div class="gp-grid">${grid}</div>`;
    if (focused) this.gp.querySelector(`[data-day="${focused}"], [data-m="${focused}"]`)?.focus();
  }

  shiftMonth(step) {
    const [y, m] = this.gpMonth.split('-').map(Number), d = new Date(Date.UTC(y, m - 1 + step, 1));
    this.gpMonth = d.toISOString().slice(0, 7);
    this.drawGoto();
  }

  gotoClick(e) {
    const nav = e.target.closest('.gp-nav'), day = e.target.closest('.gp-day');
    if (nav && !nav.disabled) this.shiftMonth(+nav.dataset.m);
    else if (day && !day.disabled) this.pickDate(day.dataset.day);
  }

  pickDate(day) {
    this.closeGoto(false);
    const item = this.goToDay(day);
    if (item) { this.focusItem(item); item.scrollIntoView({ block: 'nearest' }); }
    else this.gotoKey.focus({ preventScroll: true });
  }

  gotoKeyDown(e) {
    e.stopPropagation();
    if (e.key === 'Escape') { e.preventDefault(); this.closeGoto(); return; }
    if (e.key === 'Tab') {                         // keep Tab inside the popover
      const f = [...this.gp.querySelectorAll('button:not(:disabled)')];
      const i = f.indexOf(document.activeElement);
      e.preventDefault();
      f[(i + (e.shiftKey ? -1 : 1) + f.length) % f.length]?.focus();
      return;
    }
    const cur = document.activeElement?.dataset?.day;
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[e.key];
    if (!cur || !step) {
      if (e.key === 'PageUp' || e.key === 'PageDown') { e.preventDefault(); this.shiftMonth(e.key === 'PageUp' ? -1 : 1); }
      return;
    }
    e.preventDefault();
    // The next day with runs that way, up to a year off; across a month edge the grid turns with it.
    const has = new Set(this.app.index.days.map(x => x.day));
    let d = cur, k = 0;
    do { d = addDays(d, step); } while (!has.has(d) && ++k < 366);
    if (!has.has(d)) return;
    if (d.slice(0, 7) !== this.gpMonth) { this.gpMonth = d.slice(0, 7); this.drawGoto(); }
    this.gp.querySelector(`.gp-day[data-day="${d}"]`)?.focus();
  }

  // ── clicks and keys ─────────────────────────────────────────────────

  click(e) {
    const app = this.app;
    if (e.target.closest('.root-card')) { this.menuOpen ? this.closeMenu() : this.openMenu(); return; }
    if (e.target.closest('.fridge-card')) { this.fp ? this.closeFridges() : this.openFridges(); return; }
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const act = b.dataset.act;
    if (act === 'forget') { e.stopPropagation(); app.removeRoot(b.dataset.root); }
    else if (act === 'root') { this.closeMenu(); app.switchRoot(b.dataset.root); }
    else if (act === 'add') this.adder.open();
    else if (act === 'goto') { this.gp ? this.closeGoto() : this.openGoto(); }
    else if (act === 'day') app.set({ day: b.dataset.day });
    else if (act === 'more') this.loadMore();
    else if (act === 'type' || act === 'status') app.set({ [act]: b.dataset.value === 'all' ? null : b.dataset.value });
  }

  key(e) {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const t = e.target;
    if (t === this.card && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); this.openMenu(); return; }
    if (t === this.fridgeCard && ['Enter', ' ', 'ArrowDown', 'ArrowUp'].includes(e.key)) { e.preventDefault(); e.stopPropagation(); this.openFridges(); return; }
    if (t.closest?.('.root-pop')) { this.menuKey(e); return; }
    if (t.getAttribute?.('role') === 'option') { this.dayKey(e, t); return; }
    if (t.classList?.contains('tseg')) this.trackKey(e, t);
  }

  menuKey(e) {
    const t = e.target;
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); this.closeMenu(); return; }
    if (t.closest('.add-panel')) return;          // the field and its keys belong to AddRoot
    const its = this.items(), i = its.indexOf(t.closest('.rm-item'));
    if (e.key === 'Tab') { this.closeMenu(false); return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      its[(i + (e.key === 'ArrowDown' ? 1 : -1) + its.length) % its.length]?.focus();
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault(); its[e.key === 'Home' ? 0 : its.length - 1]?.focus();
    } else if ((e.key === 'Enter' || e.key === ' ') && i >= 0) {
      e.preventDefault(); e.stopPropagation();
      const it = its[i];
      if (it.dataset.act === 'add') this.adder.open();
      else { this.closeMenu(); this.app.switchRoot(it.dataset.root); }
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && its[i]?.dataset.root) {
      e.preventDefault();
      this.app.removeRoot(its[i].dataset.root);
    }
  }

  // role="listbox": ↑/↓ move, Enter chooses.
  dayKey(e, t) {
    const its = this.dayItems(), i = its.indexOf(t);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (e.key === 'ArrowDown' && i === its.length - 1 && this.hasMore()) {
        this.loadMore();
        this.focusItem(this.dayItems()[i + 1]);
      } else this.focusItem(its[Math.max(0, Math.min(its.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]);
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault(); this.focusItem(its[e.key === 'Home' ? 0 : its.length - 1]);
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault(); e.stopPropagation();
      this.app.set({ day: t.dataset.day });
    }
  }

  // role="radiogroup": arrows move and choose, as radio buttons do.
  trackKey(e, t) {
    const segs = [...t.parentElement.querySelectorAll('.tseg')], i = segs.indexOf(t);
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    let next = null;
    if (step) next = segs[(i + step + segs.length) % segs.length];
    else if (e.key === 'Home' || e.key === 'End') next = segs[e.key === 'Home' ? 0 : segs.length - 1];
    if (!next) return;
    e.preventDefault();
    this.app.set({ [next.dataset.act]: next.dataset.value === 'all' ? null : next.dataset.value });
    this.show.querySelector(`[data-fid="${CSS.escape(next.dataset.fid)}"]`)?.focus();
  }
}
