/*
 * player.js – Hörbuch-Player: ein <audio>-Element, Segmente, Kapitel, Position.
 *
 * Klassisches Script. Stellt window.WikiPlayer bereit.
 */
(function () {
  "use strict";

  function WikiPlayer(opts) {
    this.audio = opts.audio;
    this.ui = opts.ui;
    this.onError = opts.onError || function () {};
    this.segments = [];
    this.chapters = [];
    this.idx = 0;
    this.loadedId = null;
    this.pendingSeek = null;
    this.restoredNotice = false;
    this.renderId = null;
    this.articleTitle = "";
    this.totalCache = 0;
    this.saveAt = 0;
    this.seekLock = 0;
    this.speed = 1;
    this._sleep = null;
    this._sleepMenuOpen = false;
    this._bind();
    this.setSpeed(this.readSpeed(), false);
  }

  /* Wiedergabegeschwindigkeiten in Zykel-Reihenfolge (Start 1). */
  var SPEED_STEPS = [0.75, 1, 1.25, 1.5, 1.75, 2];

  /* ------------------------------------------------------------------ */
  /* Events                                                              */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype._bind = function () {
    var self = this;
    var a = this.audio;
    var ui = this.ui;

    a.addEventListener("loadedmetadata", function () {
      self.applySpeed(self.speed);
      if (self.pendingSeek != null) {
        var t = self.pendingSeek;
        self.pendingSeek = null;
        var max = isFinite(a.duration) && a.duration > 0 ? a.duration : null;
        if (max) t = Math.min(t, max);
        try { a.currentTime = Math.max(0, t); } catch (e) { /* egal */ }
      }
      self.updateTime();
    });
    a.addEventListener("timeupdate", function () {
      self.updateTime();
      self.savePosition(false);
    });
    a.addEventListener("durationchange", function () { self.updateTime(); });
    a.addEventListener("play", function () { self.setPlayingUI(true); });
    a.addEventListener("pause", function () {
      self.setPlayingUI(false);
      self.savePosition(true);
    });
    a.addEventListener("ended", function () { self.onEnded(); });
    a.addEventListener("error", function () {
      if (!a.src) return;
      var seg = self.current();
      var code = a.error ? a.error.code : "?";
      self.onError("Audiofehler (Code " + code + ")" + (seg ? " bei Segment " + (self.idx + 1) : "") + " – " + (seg ? seg.url : ""));
      self.setPlayingUI(false);
    });

    ui.play.addEventListener("click", function () { self.toggle(); });
    ui.prev.addEventListener("click", function () { self.prev(); });
    ui.next.addEventListener("click", function () { self.next(); });
    ui.back.addEventListener("click", function () { self.seekBy(-15); });
    ui.fwd.addEventListener("click", function () { self.seekBy(15); });
    if (ui.speed) ui.speed.addEventListener("click", function () { self.cycleSpeed(); });
    if (ui.sleep) {
      ui.sleep.addEventListener("click", function (ev) {
        ev.stopPropagation();
        self.toggleSleepMenu();
      });
    }
    if (ui.sleepMenu) {
      ui.sleepMenu.addEventListener("click", function (ev) {
        ev.stopPropagation();
        var btn = ev.target && ev.target.closest ? ev.target.closest("[data-min]") : null;
        if (!btn) return;
        var min = Number(btn.dataset.min);
        self.closeSleepMenu();
        if (min > 0) self.startSleepTimer(min);
        else self.cancelSleepTimer();
      });
    }
    document.addEventListener("click", function (ev) {
      if (!self._sleepMenuOpen) return;
      if (ui.sleep && ev.target && ui.sleep.contains && ui.sleep.contains(ev.target)) return;
      if (ui.sleepMenu && ev.target && ui.sleepMenu.contains && ui.sleepMenu.contains(ev.target)) return;
      self.closeSleepMenu();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && self._sleepMenuOpen) self.closeSleepMenu();
    });
    ui.seek.addEventListener("input", function () {
      var d = a.duration;
      self.seekLock = Date.now() + 800;
      if (!isFinite(d) || d <= 0) return;
      var target = (Number(ui.seek.value) / 1000) * d;
      try { a.currentTime = target; } catch (e) { /* egal */ }
    });
    ui.chaptersBtn.addEventListener("click", function () { self.toggleChapters(); });
    ui.chapters.addEventListener("click", function (ev) {
      var btn = ev.target.closest ? ev.target.closest("[data-start]") : null;
      if (!btn) return;
      self.jumpToChapter(Number(btn.dataset.start));
    });
    if (ui.restart) {
      ui.restart.addEventListener("click", function () {
        self.clearPosition();
        self.hideNotice();
        self.loadSegment(0, true);
      });
    }
    window.addEventListener("pagehide", function () { self.savePosition(true); });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) self.savePosition(true);
    });
    this._bindMediaSession();
  };

  WikiPlayer.prototype._bindMediaSession = function () {
    if (!("mediaSession" in navigator)) return;
    var self = this;
    var ms = navigator.mediaSession;
    function set(action, fn) {
      try { ms.setActionHandler(action, fn); } catch (e) { /* nicht unterstützt */ }
    }
    set("play", function () { self.play(); });
    set("pause", function () { self.pause(); });
    set("seekbackward", function () { self.seekBy(-15); });
    set("seekforward", function () { self.seekBy(15); });
    set("nexttrack", function () { self.next(); });
    set("previoustrack", function () { self.prev(); });
  };

  /* ------------------------------------------------------------------ */
  /* Segmente / Zustand                                                  */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.current = function () {
    return this.segments[this.idx] || null;
  };

  WikiPlayer.prototype.reset = function () {
    this.cancelSleepTimer();
    this.closeSleepMenu();
    try { this.audio.pause(); } catch (e) { /* egal */ }
    try {
      this.audio.removeAttribute("src");
      this.audio.load();
    } catch (e) { /* egal */ }
    this.segments = [];
    this.chapters = [];
    this.idx = 0;
    this.loadedId = null;
    this.pendingSeek = null;
    this.renderId = null;
    this.articleTitle = "";
    this.totalCache = 0;
    this.hideNotice();
    this.setPlayingUI(false);
    if (this.ui.chapters) {
      this.ui.chapters.innerHTML = "";
      this.ui.chapters.hidden = true;
    }
    if (this.ui.title) this.ui.title.textContent = "";
    if (this.ui.chapter) this.ui.chapter.textContent = "";
    if (this.ui.total) this.ui.total.textContent = "";
    if (this.ui.cur) this.ui.cur.textContent = "0:00";
    if (this.ui.dur) this.ui.dur.textContent = "0:00";
    if (this.ui.seek) this.ui.seek.value = "0";
  };

  WikiPlayer.prototype.setRender = function (renderId, articleTitle) {
    this.renderId = renderId;
    this.articleTitle = articleTitle || "";
  };

  WikiPlayer.prototype.setSegments = function (segs) {
    var first = this.segments.length === 0;
    this.segments = segs || [];
    this.totalCache = this.segments.reduce(function (sum, s) { return sum + (s.duration || 0); }, 0);
    if (!this.segments.length) { this.updateUI(); return; }
    if (this.idx >= this.segments.length) this.idx = this.segments.length - 1;
    this.buildChapters();
    if (first) {
      var saved = this.readPosition();
      if (saved && saved.idx >= 0 && saved.idx < this.segments.length) {
        this.idx = saved.idx;
        this.pendingSeek = saved.t || 0;
        if (saved.idx > 0 || (saved.t || 0) > 2) this.showNotice(saved);
      }
      this.loadSegment(this.idx, false, true);
    } else {
      this.updateUI();
    }
  };

  WikiPlayer.prototype.totalDuration = function () {
    return this.totalCache || 0;
  };

  /* ------------------------------------------------------------------ */
  /* Wiedergabe                                                          */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.loadSegment = function (i, autoplay, keepSeek) {
    if (!this.segments.length) return;
    i = Math.max(0, Math.min(this.segments.length - 1, i));
    this.idx = i;
    var seg = this.segments[i];
    if (!keepSeek) this.pendingSeek = null;
    this.loadedId = seg.id;
    this.audio.src = seg.url;
    try { this.audio.load(); } catch (e) { /* egal */ }
    // playbackRate kann beim src-/load()-Wechsel zurückgesetzt werden ->
    // gespeicherte Rate nach jedem Segmentwechsel erneut anwenden.
    this.applySpeed(this.speed);
    this.updateMediaSession();
    this.updateUI();
    if (autoplay) this.play();
    else this.savePosition(true);
  };

  WikiPlayer.prototype.play = function () {
    if (!this.segments.length) return;
    var seg = this.current();
    if (!this.audio.src || this.loadedId !== seg.id) {
      this.loadSegment(this.idx, true);
      return;
    }
    var self = this;
    var p;
    try { p = this.audio.play(); } catch (e) { this.onError("Wiedergabe: " + e.message); return; }
    if (p && p.catch) {
      p.catch(function (err) {
        if (err && err.name === "AbortError") return;
        self.onError("Wiedergabe nicht möglich: " + (err && err.message ? err.message : err));
      });
    }
  };

  WikiPlayer.prototype.pause = function () {
    try { this.audio.pause(); } catch (e) { /* egal */ }
  };

  WikiPlayer.prototype.toggle = function () {
    if (this.audio.paused) this.play();
    else this.pause();
  };

  WikiPlayer.prototype.next = function () {
    if (!this.segments.length) return;
    if (this.idx < this.segments.length - 1) this.loadSegment(this.idx + 1, true);
    else this.pause();
  };

  WikiPlayer.prototype.prev = function () {
    if (!this.segments.length) return;
    if (this.idx > 0) this.loadSegment(this.idx - 1, true);
    else {
      try { this.audio.currentTime = 0; } catch (e) { /* egal */ }
      this.play();
    }
  };

  WikiPlayer.prototype.seekBy = function (delta) {
    var a = this.audio;
    if (!a.src) return;
    var dur = isFinite(a.duration) ? a.duration : 0;
    var t = (a.currentTime || 0) + delta;
    if (t < 0) t = 0;
    if (dur && t > dur) t = dur;
    try { a.currentTime = t; } catch (e) { /* egal */ }
    this.seekLock = Date.now() + 600;
    this.updateTime();
  };

  WikiPlayer.prototype.onEnded = function () {
    if (this.idx < this.segments.length - 1) {
      this.loadSegment(this.idx + 1, true);
    } else {
      this.setPlayingUI(false);
      this.savePosition(true);
    }
  };

  WikiPlayer.prototype.jumpToChapter = function (startIdx) {
    if (!isFinite(startIdx)) return;
    this.loadSegment(startIdx, true);
    this.closeChapters();
  };

  WikiPlayer.prototype.toggleChapters = function () {
    var el = this.ui.chapters;
    if (!el) return;
    this.closeSleepMenu();
    el.hidden = !el.hidden;
    this.ui.chaptersBtn.classList.toggle("active", !el.hidden);
    if (!el.hidden) this.updateChapterHighlight();
  };

  WikiPlayer.prototype.closeChapters = function () {
    var el = this.ui.chapters;
    if (!el) return;
    el.hidden = true;
    this.ui.chaptersBtn.classList.remove("active");
  };

  /* ------------------------------------------------------------------ */
  /* Wiedergabegeschwindigkeit                                           */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.speedKey = function () {
    return "wiki_speed";
  };

  WikiPlayer.prototype.readSpeed = function () {
    try {
      var v = Number(localStorage.getItem(this.speedKey()));
      if (isFinite(v) && v >= 0.5 && v <= 3) return v;
    } catch (e) { /* egal */ }
    return 1;
  };

  /* Rate direkt auf das <audio>-Element anwenden (inkl. Tonhöhe halten). */
  WikiPlayer.prototype.applySpeed = function (rate) {
    var a = this.audio;
    var r = Number(rate);
    if (!isFinite(r) || r <= 0) r = 1;
    try { a.playbackRate = r; } catch (e) { /* egal */ }
    try { a.defaultPlaybackRate = r; } catch (e) { /* egal */ }
    try { if ("preservesPitch" in a) a.preservesPitch = true; } catch (e) { /* egal */ }
    try { if ("webkitPreservesPitch" in a) a.webkitPreservesPitch = true; } catch (e) { /* egal */ }
    try { if ("mozPreservesPitch" in a) a.mozPreservesPitch = true; } catch (e) { /* egal */ }
  };

  WikiPlayer.prototype.setSpeed = function (rate, persist) {
    var r = Number(rate);
    if (!isFinite(r) || r <= 0) return;
    this.speed = r;
    this.applySpeed(r);
    this.updateSpeedButton();
    if (persist !== false) {
      try { localStorage.setItem(this.speedKey(), String(r)); } catch (e) { /* egal */ }
    }
  };

  WikiPlayer.prototype.cycleSpeed = function () {
    var cur = this.speed;
    var i = SPEED_STEPS.indexOf(cur);
    var next = i >= 0 ? SPEED_STEPS[(i + 1) % SPEED_STEPS.length] : 1;
    this.setSpeed(next, true);
  };

  WikiPlayer.prototype.updateSpeedButton = function () {
    var b = this.ui.speed;
    if (!b) return;
    var label = String(Math.round(this.speed * 100) / 100) + "×";
    b.textContent = label;
    b.setAttribute("aria-label",
      "Wiedergabegeschwindigkeit " + label + " – tippen zum Ändern");
    b.classList.toggle("active", this.speed !== 1);
  };

  /* ------------------------------------------------------------------ */
  /* Sleep-Timer                                                         */
  /* ------------------------------------------------------------------ */
  /* startSleepTimer(minutes, { fadeSeconds }) – minutes darf gebrochen
   * sein (Tests), das Menü übergibt ganze Minuten. */
  WikiPlayer.prototype.startSleepTimer = function (minutes, opts) {
    var m = Number(minutes);
    if (!isFinite(m) || m <= 0) { this.cancelSleepTimer(); return; }
    opts = opts || {};
    var fadeSec = opts.fadeSeconds != null ? Number(opts.fadeSeconds) : 20;
    if (!isFinite(fadeSec) || fadeSec < 0) fadeSec = 20;

    this.cancelSleepTimer();

    var totalMs = Math.round(m * 60000);
    var fadeMs = Math.min(totalMs, Math.round(fadeSec * 1000));
    var self = this;
    var state = {
      endAt: Date.now() + totalMs,
      totalMs: totalMs,
      fadeMs: fadeMs,
      fadeId: null,
      fadeTimeout: null,
      tickId: null,
      fading: false,
    };
    this._sleep = state;

    // Restzeit-Anzeige alle 10 s aktualisieren.
    state.tickId = setInterval(function () {
      if (self._sleep !== state) return;
      if (Date.now() >= state.endAt) return; // Fade/Pause übernimmt das Ende
      self.updateSleepButton();
    }, 10000);

    // Sanftes Ausfaden kurz vor Ende.
    var untilFade = totalMs - fadeMs;
    if (untilFade <= 0) {
      this._startSleepFade(state);
    } else {
      state.fadeTimeout = setTimeout(function () {
        if (self._sleep !== state) return;
        self._startSleepFade(state);
      }, untilFade);
    }

    this.updateSleepButton();
  };

  WikiPlayer.prototype._startSleepFade = function (state) {
    var self = this;
    var a = this.audio;
    if (this._sleep !== state) return;
    if (state.fadeId) return;
    state.fading = true;
    if (state.tickId) { clearInterval(state.tickId); state.tickId = null; }

    var steps = 8;
    var startVol = (typeof a.volume === "number" && isFinite(a.volume)) ? a.volume : 1;
    if (!(startVol > 0)) startVol = 1;
    var stepMs = state.fadeMs > 0 ? Math.max(50, Math.round(state.fadeMs / steps)) : 50;
    var i = 0;

    state.fadeId = setInterval(function () {
      if (self._sleep !== state) return;
      i += 1;
      var v = startVol * (1 - i / steps);
      try { a.volume = Math.max(0, Math.min(1, v)); } catch (e) { /* egal */ }
      if (i >= steps) {
        clearInterval(state.fadeId);
        state.fadeId = null;
        self._finishSleep(state);
      }
    }, stepMs);
  };

  /* Timer-Ende: pausieren, Lautstärke zurücksetzen, Timer entfernen. */
  WikiPlayer.prototype._finishSleep = function (state) {
    if (this._sleep !== state) return;
    this._clearSleepTimers(state);
    this._sleep = null;
    try { this.audio.pause(); } catch (e) { /* egal */ }
    try { this.audio.volume = 1; } catch (e) { /* egal */ }
    this.updateSleepButton();
  };

  WikiPlayer.prototype._clearSleepTimers = function (state) {
    if (!state) return;
    if (state.tickId) { clearInterval(state.tickId); state.tickId = null; }
    if (state.fadeId) { clearInterval(state.fadeId); state.fadeId = null; }
    if (state.fadeTimeout) { clearTimeout(state.fadeTimeout); state.fadeTimeout = null; }
  };

  /* Timer beenden/abbrechen: Intervalle stoppen, Lautstärke auf 1. */
  WikiPlayer.prototype.cancelSleepTimer = function () {
    var state = this._sleep;
    this._sleep = null;
    if (state) this._clearSleepTimers(state);
    try { this.audio.volume = 1; } catch (e) { /* egal */ }
    this.updateSleepButton();
  };

  WikiPlayer.prototype.sleepRemainingMs = function () {
    if (!this._sleep) return 0;
    return Math.max(0, this._sleep.endAt - Date.now());
  };

  WikiPlayer.prototype.updateSleepButton = function () {
    var b = this.ui.sleep;
    if (!b) return;
    if (!this._sleep) {
      b.textContent = "⏱";
      b.setAttribute("aria-label", "Sleep-Timer");
      b.classList.remove("active");
      if (this.ui.sleepMenu) this.markSleepMenuActive(null);
      return;
    }
    var rest = this.sleepRemainingMs();
    var mins = Math.max(1, Math.ceil(rest / 60000));
    b.textContent = "⏱ " + mins + " min";
    b.setAttribute("aria-label", "Sleep-Timer: noch " + mins + " Minuten – tippen zum Ändern");
    b.classList.add("active");
  };

  /* Aktive Option im Menü markieren (grob über die Restzeit). */
  WikiPlayer.prototype.markSleepMenuActive = function (mins) {
    var el = this.ui.sleepMenu;
    if (!el) return;
    var buttons = el.querySelectorAll("[data-min]");
    for (var i = 0; i < buttons.length; i++) {
      var v = Number(buttons[i].dataset.min);
      var on = mins != null && v > 0 && Math.abs(v - mins) < 0.5;
      if (on) buttons[i].classList.add("active");
      else buttons[i].classList.remove("active");
    }
  };

  WikiPlayer.prototype.toggleSleepMenu = function () {
    var el = this.ui.sleepMenu;
    if (!el) return;
    if (el.hidden) this.openSleepMenu();
    else this.closeSleepMenu();
  };

  WikiPlayer.prototype.openSleepMenu = function () {
    var el = this.ui.sleepMenu;
    if (!el) return;
    this.closeChapters();
    el.hidden = false;
    this._sleepMenuOpen = true;
    if (this.ui.sleep) this.ui.sleep.setAttribute("aria-expanded", "true");
    if (this._sleep) {
      this.markSleepMenuActive(this.sleepRemainingMs() / 60000);
    } else {
      this.markSleepMenuActive(null);
    }
  };

  WikiPlayer.prototype.closeSleepMenu = function () {
    var el = this.ui.sleepMenu;
    this._sleepMenuOpen = false;
    if (!el) return;
    el.hidden = true;
    if (this.ui.sleep) this.ui.sleep.setAttribute("aria-expanded", "false");
  };

  /* ------------------------------------------------------------------ */
  /* Position (localStorage)                                             */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.posKey = function () {
    return "wiki_audio_pos_" + (this.renderId || "x");
  };

  WikiPlayer.prototype.readPosition = function () {
    try {
      var raw = localStorage.getItem(this.posKey());
      if (!raw) return null;
      var o = JSON.parse(raw);
      if (!o || o.render_id !== this.renderId) return null;
      return { idx: Number(o.idx) || 0, t: Number(o.t) || 0 };
    } catch (e) { return null; }
  };

  WikiPlayer.prototype.savePosition = function (force) {
    if (!this.renderId || !this.segments.length) return;
    var now = Date.now();
    if (!force && now - this.saveAt < 4000) return;
    this.saveAt = now;
    try {
      localStorage.setItem(this.posKey(), JSON.stringify({
        render_id: this.renderId,
        idx: this.idx,
        t: Math.round((this.audio.currentTime || 0) * 10) / 10,
        updated: now,
      }));
    } catch (e) { /* egal */ }
  };

  WikiPlayer.prototype.clearPosition = function () {
    try { localStorage.removeItem(this.posKey()); } catch (e) { /* egal */ }
  };

  WikiPlayer.prototype.playFromSaved = function () {
    this.play();
  };

  /* ------------------------------------------------------------------ */
  /* Hinweis "Weiterhören"                                               */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.showNotice = function (saved) {
    var ui = this.ui;
    if (!ui.notice || !ui.noticeText) return;
    var seg = this.segments[saved.idx];
    var text = "Weiterhören bei " + fmtSec(saved.t) + (seg ? " · " + seg.heading : "");
    ui.noticeText.textContent = text;
    ui.notice.hidden = false;
    this.restoredNotice = true;
  };

  WikiPlayer.prototype.hideNotice = function () {
    if (this.ui.notice) this.ui.notice.hidden = true;
    this.restoredNotice = false;
  };

  /* ------------------------------------------------------------------ */
  /* Kapitel                                                             */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.buildChapters = function () {
    var map = {};
    var order = [];
    this.segments.forEach(function (s, i) {
      var key = String(s.section_idx);
      var c = map[key];
      if (!c) {
        c = { key: s.section_idx, heading: s.heading || "Abschnitt", start: i, count: 0, dur: 0 };
        map[key] = c;
        order.push(c);
      }
      c.count += 1;
      c.dur += s.duration || 0;
    });
    order.sort(function (a, b) { return a.start - b.start; });
    this.chapters = order;
    this.renderChapters();
  };

  WikiPlayer.prototype.currentChapter = function () {
    var idx = this.idx;
    for (var i = 0; i < this.chapters.length; i++) {
      var c = this.chapters[i];
      if (idx >= c.start && idx < c.start + c.count) return c;
    }
    return this.chapters[this.chapters.length - 1] || null;
  };

  WikiPlayer.prototype.renderChapters = function () {
    var el = this.ui.chapters;
    if (!el) return;
    var cur = this.currentChapter();
    el.innerHTML = this.chapters.map(function (c) {
      var active = cur && cur.key === c.key;
      return '<button type="button" class="ch-item' + (active ? " active" : "") + '" data-start="' + c.start + '">' +
        '<span class="ch-head">' + escHtml(c.heading) + "</span>" +
        '<span class="ch-meta">' + fmtSec(c.dur) + " · " + c.count + " Seg.</span></button>";
    }).join("");
    this.updateChapterHighlight();
  };

  WikiPlayer.prototype.updateChapterHighlight = function () {
    var el = this.ui.chapters;
    if (!el) return;
    var cur = this.currentChapter();
    var buttons = el.querySelectorAll(".ch-item");
    for (var i = 0; i < buttons.length; i++) {
      var b = buttons[i];
      var active = cur && Number(b.dataset.start) === cur.start;
      if (active) b.classList.add("active");
      else b.classList.remove("active");
    }
  };

  /* ------------------------------------------------------------------ */
  /* Anzeige                                                             */
  /* ------------------------------------------------------------------ */
  WikiPlayer.prototype.setPlayingUI = function (playing) {
    var b = this.ui.play;
    if (!b) return;
    b.textContent = playing ? "⏸" : "▶";
    b.setAttribute("aria-label", playing ? "Pause" : "Abspielen");
    b.classList.toggle("playing", !!playing);
  };

  WikiPlayer.prototype.updateMediaSession = function () {
    if (!("mediaSession" in navigator)) return;
    try {
      if (typeof MediaMetadata !== "undefined") {
        var seg = this.current();
        navigator.mediaSession.metadata = new MediaMetadata({
          title: this.articleTitle + (seg ? " – " + seg.heading : ""),
          artist: "Wikipedia",
          album: "Wikipedia",
        });
      }
    } catch (e) { /* egal */ }
  };

  WikiPlayer.prototype.updateTime = function () {
    var a = this.audio;
    var ui = this.ui;
    var seg = this.current();
    var dur = isFinite(a.duration) && a.duration > 0 ? a.duration : (seg ? seg.duration : 0);
    var cur = a.currentTime || 0;
    if (ui.cur) ui.cur.textContent = fmtSec(cur);
    if (ui.dur) ui.dur.textContent = fmtSec(dur);
    if (ui.seek && (!this.seekLock || Date.now() > this.seekLock)) {
      var frac = dur > 0 ? Math.min(1, cur / dur) : 0;
      ui.seek.value = String(Math.round(frac * 1000));
    }
    if (ui.total && this.segments.length) {
      var before = 0;
      for (var i = 0; i < this.idx; i++) before += this.segments[i].duration || 0;
      ui.total.textContent = "Segment " + (this.idx + 1) + " von " + this.segments.length +
        " · " + fmtSec(before + cur) + " / " + fmtSec(this.totalCache || dur);
    }
  };

  WikiPlayer.prototype.updateUI = function () {
    var ui = this.ui;
    var seg = this.current();
    if (ui.title) ui.title.textContent = this.articleTitle || "";
    if (ui.chapter) ui.chapter.textContent = seg ? seg.heading : "";
    if (ui.seek) ui.seek.value = "0";
    this.updateTime();
    this.updateChapterHighlight();
    this.updateMediaSession();
  };

  function fmtSec(seconds) {
    var s = Number(seconds);
    if (!isFinite(s) || s < 0) s = 0;
    s = Math.floor(s);
    var m = Math.floor(s / 60);
    var r = s % 60;
    return m + ":" + (r < 10 ? "0" : "") + r;
  }

  function escHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  window.WikiPlayer = WikiPlayer;
})();
