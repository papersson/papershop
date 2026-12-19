/* stage.js: present-your-work's click-through engine, made from walk-me-through's walk.js
 * by script/sync-engines (edit that one). One file, no dependencies, opens from disk.
 * Every page keeps its own copy, so a page goes on working when the skill changes.
 *
 * THE PAGE FORMAT (the contract). A page loads walk.css and walk.js, then calls Stage.page(def) once:
 *
 *   { title, chapters: [string], objects: { id: object }, clicks: [click], cover?: bool | string }
 *
 *   object: { piece: 'text' | 'chip' | 'card' | 'tree' | 'code' | <custom>, ...piece data,
 *             states: { name: { x, y, s, o, cls: [class] } }, start?: name, ch?: [chapters],
 *             from?: [dx, dy], context?: true }
 *   click:  { chapter, caption, object, state, part?: selector, underline?: true,
 *             aside?: { id: state }, settle?: ms, sound?: kind, emphasis?: 'subtle' | 'normal' | 'strong',
 *             predict?: true (the one click whose caption may ask the reader to guess first),
 *             on?: word (in the film, the change fires as the caption types this word, not after the line) }
 *        or { chapter, caption?, clear: true, keep?: [ids] }
 *        or { chapter, card: true }
 *
 * Chapters are numbered from 1. x and y place an object's top left corner on a fixed 1600 by 900
 * stage (s scales it from that corner, o is opacity); cls are classes its piece's CSS reacts to.
 *
 * The model: the state at click N is the start state plus clicks 1 to N applied in order. It is
 * computed once, so #7 opens click 7 finished, Next animates one change and Back plays it in reverse.
 * - An object without `start` begins hidden at the position of its first click's state, so that
 *   click fades it in place. With `from: [dx, dy]` it begins that far away instead and travels in,
 *   so a thing enters from the side of whatever sends it.
 * - An object with `ch` is hidden outside those chapters, and shown again in them, without spending
 *   a click. Objects that appear as a chapter opens wait for the old ones to fade.
 * - A `clear` click hides every object not in `keep`. A later click on one shows it again.
 * - A `card` click opens its chapter on the chapter's title, alone on the stage. It takes no
 *   caption, and the objects come back with the click after it.
 * - `aside` moves objects that are already on the stage to another of their states as part of the
 *   click, to step back or make room for the subject. They are never lit, so it is still one change.
 * - Brightness points at the subject, the object the click changes. It is at full ink and
 *   everything else steps back (TONE below). An object marked `context` (an axis, a frame of
 *   reference) need not be any click's subject.
 * - `part` is a selector for the part of a large object the click is about (looked up inside the
 *   object, then on the whole stage): the caption goes beside it and the checker measures it. With
 *   `underline: true` a thin line is drawn under it after `settle` ms, for a part the piece cannot
 *   light by itself. There is no ring, box or glow.
 * - The caption is placed beside the subject (above or below on one line, else to a side on up to
 *   three), in its own colour. It falls to the bottom of the stage only when nothing nearer is free.
 * - Backticks in captions and labels become monospace. Everything else is escaped.
 *
 * Moving: arrow keys, space, Page Up and Down, Home, End, or a click on the stage (shift-click goes
 * back).
 *
 * Query modes for the scripts: ?check writes a JSON report into <pre id="stage-report">; ?mid=N&at=ms
 * plays click N and freezes every animation at `at` ms; ?strip lays every click out as small
 * multiples; ?still turns motion off. A page error lands on the screen, and in the report.
 * ?film plays the clicks as a video timeline: window.StageFilm = { duration, ticks, beats, seek(ms) },
 * where seek puts the exact frame for that moment on the stage (see FILM below and scripts/film.py).
 *
 * A custom piece: Stage.piece(name, (el, object, page) => { render once into el; optionally return
 * update(cls) }). It then reacts only to state classes, so it stays one object for the one-change rule.
 */
(function () {
  'use strict';
  const W = 1600, H = 900, MOVE = 900, FADE = 500, TURN = 500, CAPTION_FADE = 180, STAGGER = 90, STAGGER_SPAN = 1000;
  // FILM: one beat per click, measured on shadcn's UI SDK video. The line types out first, the change
  // starts a moment after it is finished, then the picture rests while the reader catches up: words
  // and motion never compete for the eye. Times in ms.
  const FILM = { cps: 45, lead: 250, bare: 400, rest: 800, perWord: 150, restBare: 1500, underline: 350,
    cover: 2500, card: 1800, last: 2500 };
  // Opacity of the two tones: the subject, and everything else, pushed back hard but still readable.
  // A piece pushes the rest of a list further back itself (--far in walk.css).
  const TONE = { 1: 1, 2: 0.35 };
  const pieces = {};
  const query = new URLSearchParams(location.search);
  const mode = query.has('check') ? 'check' : query.has('mid') ? 'mid' : query.has('strip') ? 'strip' :
    query.has('film') ? 'film' : 'live';
  const errors = [];
  let called = false;

  // Zero-asset layered Web Audio cue engine for interactive live mode (ruido-inspired:
  // subtle/normal/strong emphasis rearranges layers + seeded micro-variation; M toggles mute).
  const liveSound = (() => {
    let ctx = null, noiseBuf = null, enabled = true;
    const counts = Object.create(null);
    try { if (localStorage.getItem('walk_sound') === 'off') enabled = false; } catch (_) {}
    function ensure() {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      if (!ctx) ctx = new AC();
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      if (!noiseBuf && ctx) {
        const len = Math.floor(ctx.sampleRate * 0.25);
        noiseBuf = ctx.createBuffer(1, len, ctx.sampleRate);
        const ch = noiseBuf.getChannelData(0);
        let s = 2463534242;
        for (let i = 0; i < len; i++) {
          s ^= s << 13; s ^= s >>> 17; s ^= s << 5;
          ch[i] = ((s >>> 0) / 4294967295) * 2 - 1;
        }
      }
      return ctx;
    }
    function jitter(cue) {
      const n = (counts[cue] = (counts[cue] || 0) + 1);
      let h = 2166136261 ^ n;
      for (let i = 0; i < cue.length; i++) h = Math.imul(h ^ cue.charCodeAt(i), 16777619);
      return { pitch: 0.985 + (((h >>> 0) % 1000) / 1000) * 0.03, gain: 0.88 + ((((h >>> 10) >>> 0) % 1000) / 1000) * 0.24 };
    }
    function noise(c, t, freq, q, decay, peak, ftype, freqEnd) {
      if (!noiseBuf) return;
      const src = c.createBufferSource();
      src.buffer = noiseBuf;
      const flt = c.createBiquadFilter();
      flt.type = ftype || 'bandpass';
      flt.frequency.setValueAtTime(freq, t);
      if (freqEnd) flt.frequency.exponentialRampToValueAtTime(freqEnd, t + decay);
      flt.Q.setValueAtTime(q, t);
      const g = c.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(peak, t + 0.002);
      g.gain.exponentialRampToValueAtTime(0.0001, t + decay);
      src.connect(flt).connect(g).connect(c.destination);
      src.start(t); src.stop(t + decay + 0.02);
    }
    function tone(c, t, f0, f1, glide, decay, peak, wave) {
      const osc = c.createOscillator();
      osc.type = wave || 'sine';
      osc.frequency.setValueAtTime(f0, t);
      if (f1 && glide > 0) osc.frequency.exponentialRampToValueAtTime(f1, t + glide);
      const g = c.createGain();
      g.gain.setValueAtTime(0.0001, t);
      g.gain.linearRampToValueAtTime(peak, t + 0.002);
      g.gain.exponentialRampToValueAtTime(0.0001, t + decay);
      osc.connect(g).connect(c.destination);
      osc.start(t); osc.stop(t + decay + 0.02);
    }
    function play(kind, emphasis) {
      if (!enabled || !kind || kind === 'none') return;
      const c = ensure();
      if (!c) return;
      const em = emphasis || 'normal';
      const rank = em === 'strong' ? 2 : em === 'normal' ? 1 : 0;
      const j = jitter(kind);
      const t = c.currentTime + 0.003, p = j.pitch, gl = j.gain;
      if (kind === 'tap') {
        noise(c, t, 2600 * p, 2.2, 0.011, 0.026 * gl, 'highpass');
        if (rank >= 1) tone(c, t, 420 * p, 190 * p, 0.026, 0.042, 0.036 * gl, 'triangle');
        if (rank >= 2) tone(c, t, 145 * p, 72 * p, 0.045, 0.072, 0.048 * gl, 'sine');
      } else if (kind === 'tick') {
        noise(c, t, 1500 * p, 2.6, 0.012, 0.026 * gl, 'bandpass');
        tone(c, t, 600 * p, 380 * p, 0.022, 0.038, 0.030 * gl, 'sine');
        if (rank >= 1) noise(c, t, 3100 * p, 1.8, 0.008, 0.020 * gl, 'highpass');
        if (rank >= 2) tone(c, t, 220 * p, 140 * p, 0.036, 0.068, 0.038 * gl, 'sine');
      } else if (kind === 'glide') {
        noise(c, t, 880 * p, 2.2, 0.11, 0.018 * gl, 'bandpass', 1650 * p);
        if (rank >= 1) tone(c, t, 320 * p, 440 * p, 0.08, 0.09, 0.016 * gl, 'sine');
      } else if (kind === 'wipe') {
        noise(c, t, 1800 * p, 1.8, 0.095, 0.020 * gl, 'bandpass', 580 * p);
      } else if (kind === 'turn') {
        noise(c, t, 1200 * p, 1.5, 0.045, 0.016 * gl, 'bandpass', 620 * p);
        tone(c, t, 196 * p, 196 * p, 0, 0.14, 0.032 * gl, 'sine');
        if (rank >= 1) tone(c, t + 0.024, 293.66 * p, 293.66 * p, 0, 0.15, 0.026 * gl, 'sine');
      } else if (kind === 'yes') {
        noise(c, t, 2400 * p, 2.0, 0.009, 0.018 * gl, 'bandpass');
        tone(c, t, 523.25 * p, 523.25 * p, 0, 0.095, 0.030 * gl, 'sine');
        if (rank >= 1) tone(c, t + 0.045, 659.25 * p, 659.25 * p, 0, 0.12, 0.032 * gl, 'sine');
        if (rank >= 2) tone(c, t + 0.088, 783.99 * p, 783.99 * p, 0, 0.15, 0.034 * gl, 'sine');
      } else if (kind === 'no') {
        noise(c, t, 700 * p, 1.8, 0.022, 0.026 * gl, 'bandpass');
        tone(c, t, 280 * p, 195 * p, 0.055, 0.095, 0.038 * gl, 'triangle');
        if (rank >= 2) tone(c, t, 125 * p, 92 * p, 0.06, 0.11, 0.042 * gl, 'sine');
      } else if (kind === 'underline') {
        noise(c, t, 2400 * p, 2.4, 0.032, 0.014 * gl, 'bandpass');
      }
    }
    function toggle() {
      enabled = !enabled;
      try { localStorage.setItem('walk_sound', enabled ? 'on' : 'off'); } catch (_) {}
      if (enabled) play('tap', 'subtle');
      return enabled;
    }
    return { play, toggle, muted: () => !enabled };
  })();

  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const fmt = s => String(s == null ? '' : s).split('`').map((part, i) => i % 2 ? '<code>' + esc(part) + '</code>' : esc(part)).join('');
  // `on: 'word'`: in the film, the change fires as the caption types that word (Kit Langton's
  // effect.institute fires each step on a spoken word), instead of after the whole line.
  const wordAt = (caption, word) => {
    const text = String(caption || '').replace(/`/g, ''), m = new RegExp(`\\b${String(word).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\b`, 'i').exec(text);
    return m ? m.index + m[0].length : 0;
  };
  const make = (tag, cls, parent, html) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    if (parent) parent.appendChild(e);
    return e;
  };

  function report(data) {
    let pre = document.getElementById('stage-report');
    if (!pre) { pre = make('pre', '', document.body); pre.id = 'stage-report'; pre.hidden = true; }
    pre.textContent = JSON.stringify(data);
  }
  function showError(message) {
    errors.push(message);
    if (mode === 'check') { report({ errors }); return; }
    const box = document.getElementById('stage-error') || make('div', '', document.body);
    box.id = 'stage-error';
    box.textContent = errors.join('\n');
  }
  window.addEventListener('error', e => showError(e.message || String(e.error)));
  window.addEventListener('unhandledrejection', e => showError(String(e.reason)));
  window.addEventListener('load', () => setTimeout(() => {
    if (!called && !errors.length) showError('Stage.page was never called: check the page script.');
  }, 0));

  function page(def) {
    called = true;
    try { build(def); } catch (e) { showError(e.message); }
  }

  // Validate the definition and compute every click's finished state.
  function plan(def) {
    const fail = m => { throw new Error(m); };
    if (!def || !Array.isArray(def.chapters) || !def.chapters.length) fail('page needs chapters: [string, ...]');
    if (!Array.isArray(def.clicks) || !def.clicks.length) fail('page needs clicks: [click, ...]');
    const objects = def.objects || {}, ids = Object.keys(objects), nch = def.chapters.length;
    const inRange = c => Number.isInteger(c) && c >= 1 && c <= nch;
    const known = `known objects: ${ids.join(', ') || 'none'}`;
    if (def.notes != null) fail('speaker notes are gone: what the reader needs is in the captions');
    if (def.titles != null) fail("'titles' is gone: open a chapter on its title with a { chapter, card: true } click");
    ids.forEach(id => {
      const o = objects[id];
      if (!pieces[o.piece]) fail(`object '${id}' uses unknown piece '${o.piece}'; pieces: ${Object.keys(pieces).join(', ')}`);
      if (!o.states || !Object.keys(o.states).length) fail(`object '${id}' has no states`);
      if (o.start != null && !o.states[o.start]) fail(`object '${id}' starts in unknown state '${o.start}'`);
      (o.ch || []).forEach(c => inRange(c) || fail(`object '${id}' names chapter ${c}, but there are ${nch}`));
      if (o.from != null && !(Array.isArray(o.from) && o.from.length === 2 && o.from.every(Number.isFinite)))
        fail(`object '${id}': from must be [dx, dy], how far away it starts`);
    });
    let last = 0;
    def.clicks.forEach((c, i) => {
      const n = i + 1;
      if (!inRange(c.chapter)) fail(`click ${n} has chapter ${c.chapter}; chapters run from 1 to ${nch}`);
      if (c.chapter < last) fail(`click ${n} goes back from chapter ${last} to ${c.chapter}`);
      last = c.chapter;
      if (c.highlight != null) fail(`click ${n}: the highlight ring is gone; let the piece light the part, or name it with part and underline: true`);
      if (c.with != null) fail(`click ${n}: 'with' is gone; one thing is lit and the rest step back`);
      if (c.card) {
        if (i && def.clicks[i - 1].chapter === c.chapter) fail(`click ${n} is a card, but it does not open chapter ${c.chapter}`);
        if (c.caption) fail(`click ${n} is a card: it shows the chapter's title and nothing else, so it takes no caption`);
        return;
      }
      if (c.clear) {
        (c.keep || []).forEach(k => objects[k] || fail(`click ${n} keeps unknown object '${k}'; ${known}`));
        return;
      }
      const o = objects[c.object];
      if (!o) fail(`click ${n} names unknown object '${c.object}'; ${known}`);
      if (!o.states[c.state]) fail(`click ${n}: object '${c.object}' has no state '${c.state}'; its states: ${Object.keys(o.states).join(', ')}`);
      if (o.context) fail(`click ${n} changes '${c.object}', which is marked context; context is never a click's subject`);
      Object.keys(c.aside || {}).forEach(k => {
        if (!objects[k]) fail(`click ${n} moves unknown object '${k}' aside; ${known}`);
        if (k === c.object) fail(`click ${n} moves its own subject '${k}' aside`);
        if (!objects[k].states[c.aside[k]]) fail(`click ${n}: object '${k}' has no state '${c.aside[k]}'; its states: ${Object.keys(objects[k].states).join(', ')}`);
      });
      if (c.underline && !c.part) fail(`click ${n}: underline needs part, a selector for what to underline`);
      if (c.on != null && !wordAt(c.caption, c.on)) fail(`click ${n}: on '${c.on}' is not a word of its caption "${c.caption || ''}"`);
    });
    for (let ch = 1; ch <= nch; ch++) if (!def.clicks.some(c => c.chapter === ch)) fail(`chapter ${ch} has no clicks`);

    const full = (o, name) => Object.assign({ x: 0, y: 0, s: 1, o: 1, cls: [] }, o.states[name]);
    const cur = {};
    ids.forEach(id => {
      const o = objects[id];
      if (o.start != null) cur[id] = { state: o.start, shown: true };
      else {
        const first = def.clicks.find(c => c.object === id);
        cur[id] = { state: first ? first.state : Object.keys(o.states)[0], shown: false };
      }
    });
    const snap = (chapter, cause, card) => {
      const out = {};
      ids.forEach(id => {
        const o = objects[id], st = full(o, cur[id].state);
        const inCh = chapter > 0 && (!o.ch || o.ch.includes(chapter));
        // A thing that enters from a side waits that far away while it is hidden.
        const away = !cur[id].shown && o.from ? o.from : [0, 0];
        out[id] = { x: st.x + away[0], y: st.y + away[1], s: st.s, cls: st.cls, o: cur[id].shown && inCh && !card ? st.o : 0 };
      });
      return Object.assign({ chapter, objects: out }, cause);
    };
    const frames = [snap(def.cover ? 0 : def.clicks[0].chapter, { caption: '' })];
    def.clicks.forEach((c, i) => {
      if (c.card) { /* the title alone: nothing changes state */ }
      else if (c.clear) ids.forEach(id => { if (!(c.keep || []).includes(id)) cur[id].shown = false; });
      else {
        cur[c.object] = { state: c.state, shown: true };
        Object.keys(c.aside || {}).forEach(k => {
          if (!cur[k].shown) fail(`click ${i + 1} moves '${k}' aside, but it is not on the stage yet`);
          cur[k] = { state: c.aside[k], shown: true };
        });
      }
      frames.push(snap(c.chapter, { caption: c.caption || '', click: c, n: i + 1 }, !!c.card));
    });
    // What each click changed, apart from what its chapter turn or a clear hid for free.
    frames.forEach((f, p) => {
      if (!p) return;
      const prev = frames[p - 1].objects;
      f.changed = []; f.hidden = [];
      ids.forEach(id => {
        const a = prev[id], b = f.objects[id];
        if (a.o === 0 && b.o === 0) return;
        const same = a.x === b.x && a.y === b.y && a.s === b.s && a.o === b.o && a.cls.join(' ') === b.cls.join(' ');
        if (same) return;
        const freeHide = b.o === 0 && a.o > 0 && (f.click.card || f.click.clear || (objects[id].ch && !objects[id].ch.includes(f.chapter)));
        // An object with `ch` comes back with its chapter for free, as it leaves with it, and so does
        // everything a card hid. They come back quiet, so they are set dressing, not a rival to the
        // click's subject. An object moved aside is part of the click's one change.
        const afterCard = !!(frames[p - 1].click && frames[p - 1].click.card);
        const freeShow = a.o === 0 && b.o > 0 && id !== f.click.object &&
          (afterCard || (frames[p - 1].chapter !== f.chapter && objects[id].ch));
        const aside = !!(f.click.aside && id in f.click.aside);
        (freeHide || freeShow || aside ? f.hidden : f.changed).push(id);
      });
      const c = f.click;
      f.subject = c.clear || c.card ? null : c.object;
      // A subject that moves carries the eye with it, even one fading in as it goes.
      f.travelled = !!f.subject &&
        (prev[f.subject].x !== f.objects[f.subject].x || prev[f.subject].y !== f.objects[f.subject].y);
    });
    // Tones: the subject at full ink, everything else stepped back. Computed per frame, so #7 and
    // Back show the same brightness.
    frames.forEach(f => {
      f.tones = {};
      ids.forEach(id => { f.tones[id] = id === f.subject ? 1 : 2; });
    });
    return frames;
  }

  function build(def) {
    const frames = plan(def), N = def.clicks.length, first = def.cover ? 0 : 1;
    document.title = def.title || document.title;
    const root = make('div', 'stage-root', document.body);
    const reduced = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)');
    const alwaysStill = () => mode !== 'live' || query.has('still') || (reduced && reduced.matches);
    if (mode !== 'mid' && alwaysStill()) root.classList.add('w-still');
    const stage = make('div', 'w-stage', root);
    const cover = make('div', 'w-cover', stage);
    const line = make('div', 'w-underline', stage);
    const caption = make('div', 'w-caption', stage);
    const count = make('div', 'w-count', stage);
    const api = { def, stage, fmt, esc, make, W, H };

    const els = {}, updates = {}, base = {}, spans = {};
    Object.keys(def.objects || {}).forEach(id => {
      const o = def.objects[id];
      const el = make('div', `w-obj w-${o.piece}`, stage);
      el.dataset.id = id;
      const upd = pieces[o.piece](el, o, api);
      els[id] = el; base[id] = el.className;
      // A group arrives one item at a time (a stagger): parts marked w-part are numbered in order,
      // and the steps shrink for a long group so the whole arrival stays near a second.
      const parts = el.querySelectorAll('.w-part');
      parts.forEach((part, i) => part.style.setProperty('--i', i));
      spans[id] = parts.length > 1 ? (parts.length - 1) * Math.min(STAGGER, STAGGER_SPAN / (parts.length - 1)) : 0;
      if (parts.length > 1) el.style.setProperty('--step', spans[id] / (parts.length - 1) + 'ms');
      if (typeof upd === 'function') {
        updates[id] = upd;
        // Try every state now, so a bad path or token fails on load instead of at click 17.
        Object.keys(o.states).forEach(s => upd(o.states[s].cls || []));
      }
    });

    let pos = first, lineTimer = 0, captionTimer = 0, coverTimer = 0, places = [];

    function fit() {
      const w = innerWidth, h = innerHeight, k = Math.min(w / W, h / H);
      stage.style.transform = `translate(${(w - W * k) / 2}px, ${(h - H * k) / 2}px) scale(${k})`;
      api.scale = k;
    }

    // The part of its object a click is about, when it names one.
    function partOf(f) {
      const c = f.click;
      if (!c || !c.object || !c.part) return null;
      return els[c.object].querySelector(c.part) || stage.querySelector(c.part);
    }
    function placeLine(f) {
      const t = f.click && f.click.underline ? partOf(f) : null;
      if (!t || f.objects[f.click.object].o === 0) { line.classList.remove('on'); return; }
      const s = stage.getBoundingClientRect(), r = t.getBoundingClientRect(), k = api.scale || 1;
      Object.assign(line.style, {
        left: (r.left - s.left) / k + 'px', top: (r.bottom - s.top) / k + 3 + 'px', width: r.width / k + 'px',
      });
      line.classList.add('on');
    }

    // Where each click's caption goes: beside the thing it is about, so the eye reads the line and
    // is already there when the change arrives (Murch's eye trace). Measured once, over every
    // finished frame, in stage pixels, so a caption has the same place from a link, on Back and in
    // the film. null means nothing nearer was free and the line falls to the bottom of the stage.
    const boxIn = r => {
      const sr = stage.getBoundingClientRect(), k = api.scale || 1;
      return { x: (r.left - sr.left) / k, y: (r.top - sr.top) / k, w: r.width / k, h: r.height / k };
    };
    // What an object draws, as boxes: its leaves (text, marks, lines), not the frame around them, so
    // a line can sit in the empty part of a wide object. `skip` leaves out one part of it.
    function leafBoxes(el, skip) {
      const out = [];
      const add = e => { const r = e.getBoundingClientRect(); if (r.width > 0 && r.height > 0) out.push(boxIn(r)); };
      const seen = e => !e.checkVisibility || e.checkVisibility({ opacityProperty: true, visibilityProperty: true });
      if (!el.children.length) add(el);
      el.querySelectorAll('*').forEach(e => {
        if (e.children.length || (skip && skip.contains(e)) || e.closest('.is-closed') || !seen(e)) return;
        add(e);
      });
      return out;
    }
    function placeCaptions() {
      const GAP = 22, EDGE = 44, WRAPS = ['', ' wrap', ' wrap narrow'];
      const overlaps = (a, b) => a.x < b.x + b.w + 8 && b.x < a.x + a.w + 8 && a.y < b.y + b.h + 8 && b.y < a.y + a.h + 8;
      const sizeOf = (text, wrap) => {
        caption.className = 'w-caption near' + wrap;
        caption.style.left = '0px'; caption.style.top = '0px';
        caption.innerHTML = fmt(text);
        return { w: caption.offsetWidth, h: caption.offsetHeight };
      };
      const seen = [];
      for (let p = 0; p <= N; p++) {
        show(p, null, false);
        const f = frames[p], part = partOf(f), on = Object.keys(els).filter(id => f.objects[id].o > 0);
        const union = bs => {
          const x = Math.min(...bs.map(b => b.x)), y = Math.min(...bs.map(b => b.y));
          return { x, y, w: Math.max(...bs.map(b => b.x + b.w)) - x, h: Math.max(...bs.map(b => b.y + b.h)) - y };
        };
        const box = e => union([boxIn(e.getBoundingClientRect()), ...leafBoxes(e)]);
        const lit = f.subject && f.objects[f.subject].o > 0;
        // A part's caption must also keep off the rest of its own object.
        const own = part && lit ? leafBoxes(els[f.subject], part) : [];
        const subject = lit ? box(part || els[f.subject]) : null;
        // The part with whatever of its object sits level with it: a row of a table, a line of code.
        const level = own.filter(b => b.y < subject.y + subject.h && subject.y < b.y + b.h);
        seen.push({
          drawn: on.filter(id => id !== f.subject).flatMap(id => leafBoxes(els[id]).map(b => ({ id, ...b }))),
          own, subject,
          row: level.length ? union([subject, ...level]) : null,
          whole: lit && part ? box(els[f.subject]) : null,
        });
      }
      places = frames.map((f, p) => {
        if (!p || !f.caption) return null;
        const S = seen[p].subject;
        if (!S) {
          // A clear has no subject: the line takes the middle of the stage when that is empty.
          const { w: cw, h: ch } = sizeOf(f.caption, ''), c = { x: (W - cw) / 2, y: 420, w: cw, h: ch };
          return seen[p].drawn.some(b => overlaps(c, b)) ? null : { center: true };
        }
        // What the line must keep off: everything else on the stage now, and where it was a click
        // ago, since it is still moving or leaving as the line arrives.
        const others = [...seen[p].drawn, ...seen[p - 1].drawn].filter(b => b.id !== f.subject).concat(seen[p].own);
        const clampX = (x, cw) => Math.max(EDGE, Math.min(W - EDGE - cw, x));
        // Nearest first: on one line above or below the subject, then beside it on a few lines. When
        // the subject is a part with no room around it, the same places around its row, level with
        // the part, and then around its whole object.
        for (const B of [S, seen[p].row, seen[p].whole].filter(Boolean)) {
          for (const wrap of WRAPS) {
            const { w: cw, h: ch } = sizeOf(f.caption, wrap);
            const fits = c => c.y >= EDGE && c.y + ch <= H - EDGE && c.x >= EDGE && c.x + cw <= W - EDGE &&
              !others.some(b => overlaps(c, b)) && !overlaps(c, S);
            const midY = S.y + Math.max(0, (Math.min(S.h, 140) - ch) / 2);
            const ends = clampX(S.x + S.w - cw, cw);  // the line's right edge on the subject's
            const above = { x: clampX(S.x, cw), y: B.y - ch - GAP }, below = { x: clampX(S.x, cw), y: B.y + B.h + GAP };
            const above2 = { x: ends, y: above.y }, below2 = { x: ends, y: below.y };
            const right = { x: B.x + B.w + GAP * 1.5, y: midY }, left = { x: B.x - cw - GAP * 1.5, y: midY };
            const order = B !== S ? [right, left, above, below] : wrap ? [right, left, above, below, above2, below2] : [above, below, above2, below2, right, left];
            const hit = order.map(c => ({ ...c, w: cw, h: ch })).find(fits);
            if (hit) return { x: Math.round(hit.x), y: Math.round(hit.y), wrap };
          }
        }
        return null;
      });
      caption.dataset.key = '';
    }
    function placeCaption(place) {
      place = place || {};
      caption.className = 'w-caption' + (place.x != null ? ' near' + place.wrap : '') + (place.center ? ' center' : '');
      caption.style.left = place.x != null ? place.x + 'px' : '';
      caption.style.top = place.x != null ? place.y + 'px' : '';
    }
    function setCaption(p, animate) {
      const html = fmt(frames[p].caption), key = p + '|' + html;
      if (caption.dataset.key === key) return;
      caption.dataset.key = key;
      clearTimeout(captionTimer);
      const apply = () => { placeCaption(places[p]); caption.innerHTML = html; caption.classList.toggle('out', !html); };
      if (!animate) { apply(); return; }
      caption.classList.add('out');
      captionTimer = setTimeout(apply, CAPTION_FADE);
    }

    function swap(el, html, animate, timer) {
      if (el.dataset.html === html) return timer;
      el.dataset.html = html;
      clearTimeout(timer);
      if (!animate) { el.innerHTML = html; el.classList.remove('out'); return 0; }
      el.classList.add('out');
      return setTimeout(() => { el.innerHTML = html; el.classList.toggle('out', !html); }, CAPTION_FADE);
    }

    // Put frame p on the stage. `from` is the frame it moves from when animating.
    function show(p, from, animate) {
      const f = frames[p], prev = from == null ? null : frames[from];
      const turn = animate && prev && prev.chapter !== f.chapter;
      let staggered = 0;
      Object.keys(els).forEach(id => {
        const el = els[id], st = f.objects[id];
        const appearing = prev && prev.objects[id].o === 0 && st.o > 0;
        el.style.transitionDelay = turn && appearing ? TURN + 'ms' : '0ms';
        const entering = animate && appearing && spans[id] > 0;
        if (entering) { el.style.setProperty('--d', (turn ? TURN : 0) + 'ms'); staggered = Math.max(staggered, spans[id] + FADE); }
        el.style.transform = `translate(${st.x}px, ${st.y}px) scale(${st.s})`;
        const tone = f.tones[id];
        el.style.opacity = st.o * TONE[tone];
        el.className = base[id] + ` w-tone-${tone}` + (st.cls.length ? ' ' + st.cls.join(' ') : '') + (st.o === 0 ? ' w-gone' : '') + (entering ? ' w-entering' : '');
        if (updates[id]) updates[id](st.cls);
      });
      // The cover, and a card that opens a chapter: one title alone on the stage.
      const alone = f => f.chapter === 0 || !!(f.click && f.click.card);
      stage.classList.toggle('on-cover', alone(f));
      if (alone(f)) {
        const words = f.chapter === 0 ? fmt(typeof def.cover === 'string' ? def.cover : def.title) : fmt(def.chapters[f.chapter - 1]);
        coverTimer = swap(cover, words, animate && !!prev && alone(prev), coverTimer);
      }
      setCaption(p, animate);
      count.textContent = p ? `${p}/${N}` : '';
      clearTimeout(lineTimer);
      line.classList.remove('on');
      if (!animate) { placeLine(f); return; }
      const settle = f.click && f.click.settle != null ? f.click.settle : Math.max(MOVE, staggered) + (turn ? TURN : 0) + 80;
      lineTimer = setTimeout(() => placeLine(f), settle);
    }
    // ?film: the clicks as a timeline. Each beat: the caption types out (in place, the untyped part
    // laid out but invisible, so the line never shifts), the change starts FILM.lead after it ends,
    // then a rest that grows with the caption's length. A frame is a pure function of its time.
    function runFilm() {
      root.classList.add('w-film');
      const plain = s => String(s || '').replace(/`/g, '');
      const wordsIn = s => plain(s).split(/\s+/).filter(w => /\w/.test(w)).length;
      // One pass over the finished frames: what each change looks like (a verdict has its own sound).
      const marks = cls => [...stage.querySelectorAll('.' + cls)].filter(e => {
        const o = e.closest('.w-obj');
        return o && !o.classList.contains('w-gone') && parseFloat(getComputedStyle(e).opacity) > 0.05 &&
          !(e.classList.contains('hb-mark') && !e.classList.contains('on'));
      }).length;
      const measure = [];
      for (let p = 0; p <= N; p++) {
        jump(p);
        measure.push({ yes: marks('is-yes'), no: marks('is-no') });
      }
      // How each change moves: when its last motion ends, and, when a group arrives one item at a
      // time, when each item starts. Items are the same kind of element (first class) starting at
      // different times; whole objects are left out, since a chapter turn delays them on purpose.
      const motion = [null];
      for (let p = 1; p <= N; p++) {
        root.classList.add('w-still');
        show(p - 1, null, false);
        void stage.offsetHeight;
        root.classList.remove('w-still');
        show(p, p - 1, true);
        clearTimeout(captionTimer); clearTimeout(lineTimer); clearTimeout(coverTimer);
        let end = 0;
        const groups = {};
        document.getAnimations().forEach(a => {
          const el = a.effect && a.effect.target;
          if (!el || !stage.contains(el) || el === line || el === caption || el === cover) return;
          const tm = a.effect.getComputedTiming();
          end = Math.max(end, tm.endTime);
          if (el.classList.contains('w-obj') || !el.classList.length || el.closest('.is-closed')) return;
          // An item starts at its earliest animation: one element with two animations is one item.
          const g = groups[el.classList[0]] = groups[el.classList[0]] || new Map(), d = Math.round(a.effect.getTiming().delay);
          g.set(el, Math.min(d, g.has(el) ? g.get(el) : d));
        });
        const best = Object.values(groups).filter(g => g.size > 1).map(g => [...new Set(g.values())].sort((x, y) => x - y))
          .sort((x, y) => y.length - x.length || x[0] - y[0])[0];
        motion.push({ end, items: best && best.length > 1 ? best : null });
        document.getAnimations().forEach(a => a.cancel());
      }
      jump(first);

      const beats = [], sounds = [];
      let t = 0;
      if (first === 0) { beats.push({ p: 0, start: 0, typed: 0, move: 0, settle: 0, end: FILM.cover }); t = FILM.cover; }
      for (let p = 1; p <= N; p++) {
        const f = frames[p], c = f.click, text = plain(f.caption);
        const typing = Math.round(text.length / FILM.cps * 1000);
        const onWord = c.on != null ? wordAt(f.caption, c.on) : 0;
        const move = t + (onWord ? Math.round(onWord / FILM.cps * 1000) + FILM.lead / 2 : text ? typing + FILM.lead : FILM.bare);
        const turn = frames[p - 1].chapter !== f.chapter;
        let settle = c.settle != null ? c.settle : Math.max(MOVE + (turn ? TURN : 0), motion[p].end) + 80;
        if (c.underline) settle += FILM.underline;
        const rest = c.card ? FILM.card : text ? FILM.rest + FILM.perWord * wordsIn(f.caption) : FILM.restBare;
        const end = Math.max(move + settle, t + typing + FILM.lead) + rest + (p === N ? FILM.last : 0);
        beats.push({ p, start: t, typed: t + typing, move, settle: move + settle, end, chars: text.length, place: places[p] });
        // The sound of a change says what kind of change it is, one sound per meaning (Kit Langton's
        // effect.institute): a page turn, a wipe, a verdict, a thing travelling, a thing arriving.
        for (let i = 0; i < text.length; i++) sounds.push({ t: t + i * 1000 / FILM.cps, kind: 'key', space: !/\S/.test(text[i]) });
        const arrive = move + (turn ? TURN : 0);
        const prevO = c.clear || c.card ? 0 : frames[p - 1].objects[c.object].o;
        let kind = c.sound || null;
        if (!kind) {
          if (c.card) kind = 'none';  // the chapter turn is its sound
          else if (c.clear) kind = 'wipe';
          else if (measure[p].yes > measure[p - 1].yes) kind = 'yes';
          else if (measure[p].no > measure[p - 1].no) kind = 'no';
          else if (f.travelled && prevO > 0) kind = 'glide';
          else if (prevO === 0) kind = 'tick';
          else kind = 'tap';
        }
        if (turn && p > 1) sounds.push({ t: move, kind: 'turn' });
        const items = motion[p].items;
        if (items && (kind === 'tick' || kind === 'tap') && !c.sound) {
          // A staggered group sounds one tick per item, each a step higher, so the ear counts them in.
          items.forEach((d, i) => sounds.push({ t: arrive + d - items[0], kind: 'tick', step: i }));
        } else if (kind !== 'none') sounds.push({ t: kind === 'yes' || kind === 'no' ? arrive + MOVE * 0.5 : arrive, kind, ms: MOVE });
        if (c.underline) sounds.push({ t: move + settle - FILM.underline, kind: 'underline' });
        t = end;
      }
      const ticks = sounds.filter(x => x.kind !== 'key').map(x => x.t);
      let shown = null;  // the beat whose change is laid out, so a rest does not redo it

      function typeCaption(html, chars) {
        caption.classList.remove('out');
        caption.dataset.key = '';
        caption.innerHTML = html;
        const walker = document.createTreeWalker(caption, NodeFilter.SHOW_TEXT), nodes = [];
        for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
        let left = chars;
        nodes.forEach(n => {
          const v = n.nodeValue;
          if (left >= v.length) { left -= v.length; return; }
          const tail = document.createElement('span');
          tail.className = 'w-untyped';
          tail.textContent = v.slice(left);
          n.nodeValue = v.slice(0, left);
          n.parentNode.insertBefore(tail, n.nextSibling);
          left = 0;
        });
      }

      // Put the frame for time `ms` on the stage. Returns a key that is the same for two times only
      // when their frames are the same, so a renderer can reuse a still frame.
      function seek(ms) {
        ms = Math.max(0, Math.min(t, ms));
        const b = beats.find(x => ms < x.end) || beats[beats.length - 1];
        const f = frames[b.p];
        const moving = b.p > 0 && ms >= b.move;
        const at = moving ? Math.min(ms - b.move, b.settle - b.move + 400) : 0;
        if (!moving) {
          if (shown !== 'before' + b.p) { jump(b.p ? b.p - 1 : 0); shown = 'before' + b.p; }
        } else if (at < b.settle - b.move + 400 || shown !== 'after' + b.p) {
          root.classList.add('w-still');
          show(b.p - 1, null, false);
          void stage.offsetHeight;
          root.classList.remove('w-still');
          show(b.p, b.p - 1, true);
          clearTimeout(captionTimer); clearTimeout(lineTimer); clearTimeout(coverTimer);
          cover.innerHTML = cover.dataset.html || ''; cover.classList.remove('out');
          if (b.p && f.click.underline && at >= b.settle - b.move - FILM.underline) placeLine(f);
          document.getAnimations().forEach(a => {
            a.pause();
            const under = a.effect && a.effect.target === line;
            a.currentTime = under ? at - (b.settle - b.move - FILM.underline) : at;
          });
          shown = at >= b.settle - b.move + 400 ? 'after' + b.p : 'moving';
        }
        const chars = b.p === 0 ? 0 : Math.min(b.chars, Math.floor((ms - b.start) * FILM.cps / 1000));
        placeCaption(b.place);
        typeCaption(b.p ? fmt(f.caption) : '', chars);
        count.textContent = '';
        return [b.p, chars, moving ? Math.round(at) : -1].join(':');
      }
      window.StageFilm = { duration: t, ticks, sounds, beats, seek, ready: true };
      seek(0);
    }
    function jump(p) {
      root.classList.add('w-still');
      show(p, null, false);
      void stage.offsetHeight;
      if (!alwaysStill()) root.classList.remove('w-still');
    }
    function liveCue(p, from) {
      if (mode !== 'live' || p <= 0) return;
      const f = frames[p], prev = frames[from], c = f.click || {};
      if (p < from) { liveSound.play('tap', 'subtle'); return; }
      const turn = prev && prev.chapter !== f.chapter;
      let kind = c.sound || null;
      let emphasis = c.emphasis || (turn ? 'strong' : 'normal');
      if (!kind) {
        if (c.card) { kind = 'turn'; emphasis = c.emphasis || 'normal'; }
        else if (c.clear) kind = 'wipe';
        else if (f.subject && els[f.subject] && els[f.subject].classList.contains('is-yes')) { kind = 'yes'; emphasis = c.emphasis || 'strong'; }
        else if (f.subject && els[f.subject] && els[f.subject].classList.contains('is-no')) { kind = 'no'; emphasis = c.emphasis || 'strong'; }
        else if (f.travelled && prev && prev.objects[f.subject] && prev.objects[f.subject].o > 0) kind = 'glide';
        else if (prev && f.subject && prev.objects[f.subject] && prev.objects[f.subject].o === 0) kind = 'tick';
        else kind = 'tap';
      }
      if (turn && kind !== 'turn' && from > 0) liveSound.play('turn', 'subtle');
      liveSound.play(kind, emphasis);
    }
    function go(p) {
      p = Math.max(first, Math.min(N, p));
      if (p === pos) return;
      const from = pos;
      pos = p;
      if (Math.abs(p - from) === 1 && !alwaysStill()) show(p, from, true); else jump(p);
      liveCue(p, from);
      history.replaceState(null, '', '#' + p);
    }
    const fromHash = () => { const n = parseInt(location.hash.slice(1), 10); return Number.isFinite(n) ? n : first; };

    fit();
    root.classList.add('w-still');
    placeCaptions();
    if (mode === 'check') return runCheck(def, frames, { root, stage, caption, count, cover, els, show, fit, partOf, places });
    if (mode === 'strip') return runStrip(def, frames, { root, stage, caption, show, first });

    addEventListener('resize', fit);
    if (mode === 'mid') {
      const n = Math.max(1, Math.min(N, parseInt(query.get('mid'), 10) || 1)), at = parseFloat(query.get('at')) || MOVE / 2;
      root.classList.add('w-still');
      show(n - 1, null, false);
      void stage.offsetHeight;
      root.classList.remove('w-still');
      show(n, n - 1, true);
      clearTimeout(captionTimer); clearTimeout(lineTimer); clearTimeout(coverTimer);
      placeCaption(places[n]);
      caption.innerHTML = fmt(frames[n].caption); caption.classList.toggle('out', at < CAPTION_FADE);
      document.getAnimations().forEach(a => { a.pause(); a.currentTime = at; });
      const turn = frames[n - 1].chapter !== frames[n].chapter;
      const c = frames[n].click, settle = c.settle != null ? c.settle : MOVE + (turn ? TURN : 0) + 80;
      if (at >= settle) placeLine(frames[n]);
      return;
    }
    if (mode === 'film') return runFilm();
    pos = Math.max(first, Math.min(N, fromHash()));
    jump(pos);
    // A page with its own typeface measures again once it has loaded.
    if (document.fonts && document.fonts.status !== 'loaded') document.fonts.ready.then(() => { placeCaptions(); jump(pos); });
    addEventListener('hashchange', () => go(fromHash()));
    addEventListener('keydown', e => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key;
      if (k === 'ArrowRight' || k === 'ArrowDown' || k === 'PageDown' || (k === ' ' && !e.shiftKey)) go(pos + 1);
      else if (k === 'ArrowLeft' || k === 'ArrowUp' || k === 'PageUp' || (k === ' ' && e.shiftKey)) go(pos - 1);
      else if (k === 'Home') go(first);
      else if (k === 'End') go(N);
      else if (k === 'm' || k === 'M') liveSound.toggle();
      else return;
      e.preventDefault();
    });
    root.addEventListener('click', e => go(pos + (e.shiftKey ? -1 : 1)));
    if (reduced && reduced.addEventListener) reduced.addEventListener('change', () => root.classList.toggle('w-still', alwaysStill()));
  }

  // ?check: walk every click finished, measure the text on the stage, write the report.
  function runCheck(def, frames, v) {
    const N = def.clicks.length, first = def.cover ? 0 : 1;
    v.fit();
    const k = 1 / (v.stage.getBoundingClientRect().width / W);
    const sr = v.stage.getBoundingClientRect();
    const out = {
      title: def.title, clicks: N, cover: !!def.cover, chapters: def.chapters,
      viewport: [innerWidth, innerHeight], stageBox: [sr.left, sr.top, sr.width, sr.height],
      errors, frames: [], placeholders: Object.values(def.objects || {}).filter(o => o.placeholder).length,
      prose: [def.title, ...def.chapters].filter(Boolean).map(String),
    };
    const visible = (el, stop) => {
      for (let e = el; e && e !== stop.parentNode; e = e.parentElement) {
        const cs = getComputedStyle(e);
        if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) < 0.05) return false;
      }
      return true;
    };
    const boxOf = node => {
      const range = document.createRange();
      range.selectNodeContents(node);
      const rs = [...range.getClientRects()].filter(r => r.width > 0 && r.height > 0);
      if (!rs.length) return null;
      const l = Math.min(...rs.map(r => r.left)), t = Math.min(...rs.map(r => r.top));
      const r = Math.max(...rs.map(r => r.right)), b = Math.max(...rs.map(r => r.bottom));
      // Each line's own box too: text that wraps covers two lines, not the rectangle around them.
      const lines = rs.map(q => ({ x: (q.left - sr.left) * k, y: (q.top - sr.top) * k, w: q.width * k, h: q.height * k }));
      return { x: (l - sr.left) * k, y: (t - sr.top) * k, w: (r - l) * k, h: (b - t) * k, lines: rs.length, boxes: lines };
    };
    const textsIn = (el, owner, scale) => {
      const found = [], walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        if (!n.nodeValue.trim() || !visible(n.parentElement, el) || n.parentElement.closest('.is-closed')) continue;
        const box = boxOf(n);
        if (box) found.push(Object.assign(box, { owner, text: n.nodeValue.trim().slice(0, 40),
          size: Math.round(parseFloat(getComputedStyle(n.parentElement).fontSize) * scale * 10) / 10,
          code: !!n.parentElement.closest('code, .w-code, .w-mono, .w-chip-value, .w-tree-row') }));
      }
      return found;
    };
    const stageBox = el => {
      const r = el.getBoundingClientRect();
      return { x: (r.left - sr.left) * k, y: (r.top - sr.top) * k, w: r.width * k, h: r.height * k };
    };
    const ids = Object.keys(v.els), objects = def.objects || {};
    out.unused = ids.filter(id => !objects[id].context && !def.clicks.some(c => c.object === id));
    const seen = new Set();
    for (let p = first; p <= N; p++) {
      v.show(p, null, false);
      void v.stage.offsetHeight;
      const f = frames[p], c = f.click || {};
      const texts = [];
      const labels = [];
      const says = [];
      ids.forEach(id => {
        if (f.objects[id].o === 0) return;
        texts.push(...textsIn(v.els[id], id, f.objects[id].s));
        // Whole runs of words on the stage, for the checker to hold against the caption.
        v.els[id].querySelectorAll('*').forEach(e => {
          if (e.children.length || e.closest('code, .w-code, .w-mono, .w-chip-value, .w-tree-row') || !visible(e, v.els[id])) return;
          if (e.textContent.trim().split(/\s+/).length >= 3) says.push(e.textContent.trim());
        });
        if (!v.els[id].children.length && v.els[id].textContent.trim().split(/\s+/).length >= 3 && !v.els[id].closest('.w-mono')) says.push(v.els[id].textContent.trim());
        v.els[id].querySelectorAll('.w-chip-label, .w-card-title, .w-card-field').forEach(e => {
          if (visible(e, v.els[id]) && e.textContent.trim()) labels.push(`${id} "${e.textContent.trim()}"`);
        });
      });
      const chrome = [['caption', v.caption], ['count', v.count]];
      if (p === 0 || c.card) chrome.push(['cover', v.cover]);
      chrome.forEach(([name, el]) => texts.push(...textsIn(el, name, 1)));
      texts.forEach(t => { if (!t.code && t.owner !== 'count') seen.add(t.text); });
      const overlaps = [], outside = [];
      for (let i = 0; i < texts.length; i++) {
        const a = texts[i];
        if (a.x < -1 || a.y < -1 || a.x + a.w > W + 1 || a.y + a.h > H + 1) outside.push(`${a.owner} "${a.text}"`);
        for (let j = i + 1; j < texts.length; j++) {
          const b = texts[j];
          const hit = (p, q) => Math.min(p.x + p.w, q.x + q.w) - Math.max(p.x, q.x) > 2 && Math.min(p.y + p.h, q.y + q.h) - Math.max(p.y, q.y) > 2;
          if (a.boxes.some(p => b.boxes.some(q => hit(p, q)))) overlaps.push(`${a.owner} "${a.text}" and ${b.owner} "${b.text}"`);
        }
      }
      const place = v.places[p];
      const entry = {
        n: p, chapter: f.chapter, caption: f.caption, clear: !!c.clear, card: !!c.card,
        object: c.object || null, state: c.state || null,
        changed: f.changed || [], hidden: f.hidden || [], aside: Object.keys(c.aside || {}), overlaps, outside,
        captionPlace: !f.caption ? null : !place ? 'bottom' : place.center ? 'middle' : 'beside',
        subject: f.subject || null, travelled: !!f.travelled, labels, says, predict: !!c.predict,
        lit: ids.filter(id => f.objects[id].o > 0 && f.tones[id] === 1),
        small: texts.filter(t => t.size < 20).map(t => `${t.owner} "${t.text}" at ${t.size}px`),
      };
      if (f.subject && f.objects[f.subject].o > 0) {
        const t = v.partOf(f) || v.els[f.subject];
        if (t) entry.subjectBox = stageBox(t);
      }
      if (c.part && f.objects[c.object].o > 0) {
        const t = v.partOf(f);
        entry.part = { selector: c.part, found: !!t, visible: !!t && visible(t, v.stage) };
      }
      out.frames.push(entry);
      if (f.caption) out.prose.push(String(f.caption));
    }
    out.prose.push(...seen);
    report(out);
  }

  // ?strip: every click's finished state as small multiples, captions underneath.
  function runStrip(def, frames, v) {
    const N = def.clicks.length;
    v.root.classList.add('w-strip-mode');
    const grid = make('div', 'w-strip', document.body);
    make('h1', 'w-strip-title', grid, fmt(def.title));
    const cells = make('div', 'w-strip-cells', grid);
    for (let p = v.first; p <= N; p++) {
      v.show(p, null, false);
      void v.stage.offsetHeight;
      const cell = make('figure', 'w-strip-cell', cells);
      const frame = make('div', 'w-strip-frame', cell);
      const clone = v.stage.cloneNode(true);
      clone.style.transform = 'scale(0.25)';
      clone.querySelectorAll('.w-caption, .w-count').forEach(e => e.remove());
      frame.appendChild(clone);
      make('figcaption', '', cell, `<b>${p ? p + '/' + N : 'cover'}</b> ${fmt(frames[p].caption)}`);
    }
    v.root.style.display = 'none';
  }

  /* ---------------- pieces ---------------- */

  // text: { text | html, size?, width?, align?, tone?: 'a'|'b'|'c'|'dim', verdict?: 'yes'|'no', mono? }
  pieces.text = (el, o) => {
    el.innerHTML = o.html != null ? o.html : fmt(o.text);
    if (o.size) el.style.fontSize = o.size + 'px';
    if (o.width) { el.style.width = o.width + 'px'; el.style.whiteSpace = 'normal'; }
    if (o.align) el.style.textAlign = o.align;
    if (o.tone) el.classList.add('tone-' + o.tone);
    if (o.verdict) el.classList.add('is-' + o.verdict);
    if (o.mono) el.classList.add('w-mono');
    if (o.placeholder) el.classList.add('is-placeholder');
  };

  // chip: { value, label?, tone? } one small named value that travels. Class 'no-label' fades its
  // label, for a chip that has docked in a card field that already names it.
  pieces.chip = (el, o) => {
    el.innerHTML = (o.label ? `<span class="w-chip-label">${fmt(o.label)}</span>` : '') +
      `<span class="w-chip-value">${fmt(o.value)}</span>`;
    if (o.tone) el.classList.add('tone-' + o.tone);
  };

  // card: { title, fields: [name], w?, labelWidth? } a named container. Objects move into a field by
  // taking the position Stage.slot(card, cardState, field) gives.
  const CARD = { head: 64, row: 56, pad: 24 };
  pieces.card = (el, o) => {
    const fields = o.fields || [], lw = o.labelWidth || 150;
    el.style.width = (o.w || 520) + 'px';
    el.style.height = CARD.head + fields.length * CARD.row + CARD.pad + 'px';
    make('div', 'w-card-title w-part', el, fmt(o.title || ''));
    fields.forEach((f, i) => {
      const row = make('div', 'w-card-field w-part', el);
      row.dataset.field = f;
      Object.assign(row.style, { top: CARD.head + i * CARD.row + 'px', width: lw + 'px' });
      make('span', '', row, fmt(f));
    });
  };
  const slot = (card, state, field) => {
    const st = card.states[state], i = (card.fields || []).indexOf(field);
    if (!st || i < 0) throw new Error(`Stage.slot: card has no state '${state}' or no field '${field}'`);
    return { x: (st.x || 0) + (card.labelWidth || 150) + 32, y: (st.y || 0) + CARD.head + i * CARD.row + 4 };
  };

  // tree: { data } (JSON) or { text } (protobuf text format), row?, indent?. Rows are addressed by
  // paths like order.item[1].qty. Classes: 'lit:PATH' lights a row, 'under:PATH' underlines one,
  // 'at:PATH' puts the marker beside it (it glides from row to row).
  function protoText(src) {
    const toks = src.replace(/#[^\n]*/g, '').match(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[{}<>:]|[^\s{}<>:]+/g) || [];
    let i = 0;
    const add = (obj, k, v) => {
      if (!(k in obj)) obj[k] = v;
      else { if (!Array.isArray(obj[k]) || !obj[k].__rep) { obj[k] = [obj[k]]; obj[k].__rep = true; } obj[k].push(v); }
    };
    const scalar = t => /^["']/.test(t) ? t.slice(1, -1) : /^-?\d+(\.\d+)?$/.test(t) ? Number(t) : t === 'true' ? true : t === 'false' ? false : t;
    const block = close => {
      const obj = {};
      while (i < toks.length && toks[i] !== close) {
        const key = toks[i++];
        if (toks[i] === ':') i++;
        if (toks[i] === '{' || toks[i] === '<') { const c = toks[i++] === '{' ? '}' : '>'; add(obj, key, block(c)); i++; }
        else add(obj, key, scalar(toks[i++]));
      }
      return obj;
    };
    return block(undefined);
  }
  pieces.tree = (el, o) => {
    const data = o.text != null ? protoText(o.text) : o.data, rowH = o.row || 40, ind = o.indent || 30;
    const rows = [];
    const walk = (val, path, label, depth, parent) => {
      if (Array.isArray(val)) { val.forEach((v, i) => walk(v, `${path}[${i}]`, `${label}[${i}]`, depth, parent)); return; }
      const me = rows.length;
      const isObj = val !== null && typeof val === 'object';
      rows.push({ path, label, depth, parent, value: isObj ? undefined : val });
      if (isObj) Object.keys(val).forEach(k => walk(val[k], path ? `${path}.${k}` : k, k, depth + 1, me));
    };
    Object.keys(data || {}).forEach(k => walk(data[k], k, k, 0, -1));
    const width = o.w || 520;
    Object.assign(el.style, { width: width + 'px', height: rows.length * rowH + 'px' });
    const svgNS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'w-tree-lines');
    svg.setAttribute('width', width); svg.setAttribute('height', rows.length * rowH);
    let d = '';
    const byPath = {};
    rows.forEach((r, i) => {
      const left = 26 + r.depth * ind, row = make('div', 'w-tree-row w-part', el);
      row.dataset.path = r.path;
      Object.assign(row.style, { top: i * rowH + 'px', left: left + 'px', height: rowH + 'px' });
      const v = r.value;
      const val = v === undefined ? '' : typeof v === 'string' ? `<span class="w-tree-v is-str">"${esc(v)}"</span>` : `<span class="w-tree-v">${esc(v)}</span>`;
      row.innerHTML = `<span class="w-tree-k">${esc(r.label)}</span>${v === undefined ? '' : '<span class="w-tree-p">:</span> ' + val}`;
      byPath[r.path] = { row, i };
      if (r.parent >= 0) {
        const px = 26 + rows[r.parent].depth * ind + 8, py = r.parent * rowH + rowH * 0.78, cy = i * rowH + rowH / 2;
        d += `M${px} ${py}V${cy}H${left - 6}`;
      }
    });
    const path = document.createElementNS(svgNS, 'path');
    path.setAttribute('d', d);
    svg.appendChild(path);
    el.insertBefore(svg, el.firstChild);
    const marker = make('div', 'w-tree-marker', el, '▸');
    return cls => {
      const pick = pre => cls.filter(c => c.startsWith(pre)).map(c => {
        const p = c.slice(pre.length);
        if (!byPath[p]) throw new Error(`tree: no row at '${p}'; rows: ${Object.keys(byPath).join(', ')}`);
        return p;
      });
      const lit = pick('lit:'), under = pick('under:'), at = pick('at:');
      Object.keys(byPath).forEach(p => {
        byPath[p].row.classList.toggle('is-lit', lit.includes(p));
        byPath[p].row.classList.toggle('is-under', under.includes(p));
      });
      if (at.length) {
        const r = byPath[at[0]];
        marker.style.transform = `translate(${parseFloat(r.row.style.left) - 24}px, ${r.i * rowH}px)`;
        marker.style.lineHeight = rowH + 'px';
      }
      marker.classList.toggle('on', at.length > 0);
    };
  };

  // code: { lines: [string | [mark, string] | { id, text, mark?, hidden? }], slots?: { name: { value: text } } }
  // with marks in the margin, drawn as badges so they cannot be read as line numbers. Classes 'lit:3'
  // or 'lit:3-5' light lines (counted from 1, or 'lit:ID' by a line's id) and dim the rest; 'marks'
  // dims the code and leaves the badges bright, to introduce them.
  // Code that changes in place (after Kit Langton's effect.institute): a line's text may hold
  // {{name}} slots, each showing one of its values, the first by default. 'set:name=value' changes
  // just that part: the old text leaves, the new one arrives, and the rest of the line slides to make
  // room, so the eye sees what changed and nothing else moves. A line with `hidden: true` is closed
  // until 'show:ID' opens it, and the lines below slide down. Keep text every value shares outside
  // the slot, so only the difference moves.
  pieces.code = (el, o) => {
    const slots = o.slots || {};
    const code = (text) => {
      const hash = text.search(/(^|\s)(#|\/\/)/);
      return hash < 0 ? esc(text) : esc(text.slice(0, hash)) + `<span class="w-code-c">${esc(text.slice(hash))}</span>`;
    };
    const ids = {}, hidden = {};
    const lines = (o.lines || []).map((l, i) => Array.isArray(l) ? { mark: l[0], text: l[1] } : typeof l === 'string' ? { text: l } : l);
    const slotEls = {};
    const rows = lines.map((l, i) => {
      const row = make('div', 'w-code-line w-part', el);
      const parts = String(l.text).split(/\{\{(\w+)\}\}/);
      const body = parts.map((part, k) => {
        if (k % 2 === 0) return code(part);
        if (!slots[part]) throw new Error(`code: line ${i + 1} uses slot '${part}', which slots does not define`);
        const first = Object.keys(slots[part])[0];
        return `<span class="w-slot" data-slot="${part}" style="width:${String(slots[part][first]).length}ch"><span class="w-slot-v">${esc(slots[part][first])}</span></span>`;
      }).join('');
      row.innerHTML = `<span class="w-code-m">${l.mark ? `<span class="w-code-badge">${esc(l.mark)}</span>` : ''}</span><code>${body || ' '}</code>`;
      row.dataset.line = i + 1;
      if (l.id) { ids[l.id] = i + 1; row.dataset.id = l.id; }
      if (l.hidden) { if (!l.id) throw new Error(`code: hidden line ${i + 1} needs an id, for 'show:ID'`); hidden[l.id] = row; }
      row.querySelectorAll('.w-slot').forEach(e => (slotEls[e.dataset.slot] = slotEls[e.dataset.slot] || []).push(e));
      return row;
    });
    el.classList.add('w-code');
    return cls => {
      const on = new Set();
      cls.filter(c => c.startsWith('lit:')).forEach(c => {
        const v = c.slice(4);
        if (ids[v]) { on.add(ids[v]); return; }
        const [a, b] = v.split('-').map(Number);
        if (!(a >= 1 && (b || a) <= rows.length)) throw new Error(`code: no line ${v}; lines run 1 to ${rows.length}, ids: ${Object.keys(ids).join(', ') || 'none'}`);
        for (let n = a; n <= (b || a); n++) on.add(n);
      });
      const set = {};
      cls.filter(c => c.startsWith('set:')).forEach(c => {
        const [name, value] = c.slice(4).split('=');
        if (!slots[name] || !(value in slots[name])) throw new Error(`code: no slot value '${c.slice(4)}'; slots: ${Object.keys(slots).map(k => k + '=' + Object.keys(slots[k]).join('|')).join(', ') || 'none'}`);
        set[name] = value;
      });
      const shown = new Set(cls.filter(c => c.startsWith('show:')).map(c => {
        const id = c.slice(5);
        if (!hidden[id]) throw new Error(`code: 'show:${id}' names no hidden line; hidden: ${Object.keys(hidden).join(', ') || 'none'}`);
        return id;
      }));
      Object.keys(slotEls).forEach(name => {
        const value = set[name] || Object.keys(slots[name])[0], text = String(slots[name][value]);
        slotEls[name].forEach(e => {
          if (e.dataset.value === value) return;
          const first = e.dataset.value == null;
          e.dataset.value = value;
          e.style.width = text.length + 'ch';
          const v = document.createElement('span');
          v.className = 'w-slot-v' + (first ? '' : ' w-new');
          v.textContent = text;
          e.replaceChildren(v);
        });
      });
      Object.keys(hidden).forEach(id => hidden[id].classList.toggle('is-closed', !shown.has(id)));
      rows.forEach((r, i) => r.classList.toggle('is-lit', on.has(i + 1)));
      el.classList.toggle('has-lit', on.size > 0);
      el.classList.toggle('show-marks', cls.includes('marks'));
    };
  };

  window.Stage = { page, piece: (name, render) => { pieces[name] = render; }, slot, fmt, esc, sound: liveSound, W, H };
})();
