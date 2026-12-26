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
    this._pop = null; /* "speed" | "sleep" – höchstens ein Popover offen */
    this.onResynth = opts.onResynth || null;
    this.resynthing = {}; /* section_idx -> true, solange eine Anfrage läuft */
    this._bind();
    this.setSpeed(this.readSpeed(), false);
  }

  /* Grenzen, Schrittweite und Schnellwahl-Werte. */
  var SPEED_MIN = 0.5, SPEED_MAX = 3.0, SPEED_STEP = 0.05;
  var SLEEP_MIN = 0.5, SLEEP_MAX = 600, SLEEP_FADE = 20;

  /* Zahl aus Text lesen – deutsches Komma erlaubt ("0,95" -> 0.95),
   * Leerzeichen werden ignoriert. Liefert null bei ungültiger Eingabe. */
  function parseNum(str) {
    var s = String(str == null ? "" : str).replace(/\s+/g, "").replace(",", ".");
    if (!/^\+?(\d+(\.\d*)?|\.\d+)$/.test(s)) return null;
    var v = Number(s);
    return isFinite(v) ? v : null;
  }

  function clampNum(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function round2(v) { return Math.round(v * 100) / 100; }
  /* 1 -> "1", 1.5 -> "1.5", 0.95 -> "0.95" */
  function fmtRate(v) { return String(round2(Number(v))); }
  function fmtClock(ts) {
    var d = new Date(ts);
    return (d.getHours() < 10 ? "0" : "") + d.getHours() + ":" +
      (d.getMinutes() < 10 ? "0" : "") + d.getMinutes();
  }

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
    if (ui.speed) {
      ui.speed.addEventListener("click", function (ev) {
        ev.stopPropagation();
        self.toggleSpeedMenu();
      });
    }
    if (ui.speedMenu) {
      ui.speedMenu.addEventListener("click", function (ev) { ev.stopPropagation(); });
      if (ui.speedChips) {
        ui.speedChips.addEventListener("click", function (ev) {
          var b = ev.target && ev.target.closest ? ev.target.closest("[data-rate]") : null;
          if (!b) return;
          self.applySpeedChip(Number(b.dataset.rate));
        });
      }
    }
    if (ui.speedMinus) ui.speedMinus.addEventListener("click", function () { self.stepSpeed(-1); });
    if (ui.speedPlus) ui.speedPlus.addEventListener("click", function () { self.stepSpeed(1); });
    if (ui.speedOk) ui.speedOk.addEventListener("click", function () { self.applySpeedField("commit"); });
    if (ui.speedInput) {
      ui.speedInput.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") { ev.preventDefault(); self.applySpeedField("commit"); }
      });
      ui.speedInput.addEventListener("input", function () { self.clearSpeedError(); });
      /* focusout: gültigen Wert übernehmen, ungültigen verwerfen (kein Fehler).
       * Verzögert, damit ein Klick auf einen Button im Popover (OK, Chip, ±)
       * nicht erst den blur-Wert anwendet und den Klick-Handler überholt. */
      ui.speedInput.addEventListener("blur", function () {
        if (self._pop !== "speed") return;
        setTimeout(function () {
          if (self._pop !== "speed") return;
          if (ui.speedMenu && document.activeElement && ui.speedMenu.contains(document.activeElement)) return;
          self.applySpeedField("blur");
        }, 0);
      });
    }
    if (ui.sleep) {
      ui.sleep.addEventListener("click", function (ev) {
        ev.stopPropagation();
        self.toggleSleepMenu();
      });
    }
    if (ui.sleepMenu) ui.sleepMenu.addEventListener("click", function (ev) { ev.stopPropagation(); });
    if (ui.sleepChips) {
      ui.sleepChips.addEventListener("click", function (ev) {
        var b = ev.target && ev.target.closest ? ev.target.closest("[data-min]") : null;
        if (!b) return;
        var m = Number(b.dataset.min);
        if (ui.sleepInput) ui.sleepInput.value = String(m);
        self.startSleepFromMenu(m);
      });
    }
    if (ui.sleepStart) ui.sleepStart.addEventListener("click", function () { self.startSleepFromMenu(); });
    if (ui.sleepOff) {
      ui.sleepOff.addEventListener("click", function () {
        self.cancelSleepTimer();
        self.closeSleepMenu();
      });
    }
    if (ui.sleepInput) {
      ui.sleepInput.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter") { ev.preventDefault(); self.startSleepFromMenu(); }
      });
      ui.sleepInput.addEventListener("input", function () { self.setSleepHint(""); });
      ui.sleepInput.addEventListener("blur", function () {
        if (self._pop !== "sleep") return;
        setTimeout(function () {
          if (self._pop !== "sleep") return;
          if (ui.sleepMenu && document.activeElement && ui.sleepMenu.contains(document.activeElement)) return;
          self.setSleepHint("");
        }, 0);
      });
    }
    /* Außenklick schließt das offene Popover (nicht abbrechen/übernehmen:
     * der Wert wurde ggf. schon beim focusout übernommen). */
    document.addEventListener("click", function (ev) {
      if (!self._pop) return;
      if (ui.speedMenu && ui.speedMenu.contains(ev.target)) return;
      if (ui.sleepMenu && ui.sleepMenu.contains(ev.target)) return;
      if (ui.speed && ui.speed.contains(ev.target)) return;
      if (ui.sleep && ui.sleep.contains(ev.target)) return;
      self.closePops();
    });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && self._pop) self.closePops();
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
      /* Der ↻-Knopf sitzt neben dem Kapitel-Button und darf nicht springen. */
      var regen = ev.target.closest ? ev.target.closest("[data-regen]") : null;
      if (regen) {
        ev.preventDefault();
        ev.stopPropagation();
        self.requestResynth(Number(regen.dataset.regen));
        return;
      }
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
    this.closePops();
    try { this.audio.pause(); } catch (e) { /* egal */ }
    try {
      this.audio.removeAttribute("src");
      this.audio.load();
    } catch (e) { /* egal */ }
    this.segments = [];
    this.chapters = [];
    this.resynthing = {};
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
    this.closePops();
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
    this.markSpeedChips(r);
    if (persist !== false) {
      try { localStorage.setItem(this.speedKey(), String(r)); } catch (e) { /* egal */ }
    }
  };

  WikiPlayer.prototype.updateSpeedButton = function () {
    var b = this.ui.speed;
    if (!b) return;
    var label = fmtRate(this.speed) + "×";
    b.textContent = label;
    b.setAttribute("aria-label",
      "Wiedergabegeschwindigkeit " + label + " – tippen zum Ändern");
    b.classList.toggle("active", Math.abs(this.speed - 1) > 1e-9);
  };

  /* ---------------- Tempo-Popover ---------------- */
  WikiPlayer.prototype.setSpeedField = function (rate) {
    var inp = this.ui.speedInput;
    if (!inp) return;
    inp.value = fmtRate(rate);
  };

  WikiPlayer.prototype.clearSpeedError = function () {
    var inp = this.ui.speedInput;
    if (this.ui.speedHint) this.ui.speedHint.textContent = "";
    if (inp) {
      inp.classList.remove("invalid");
      inp.removeAttribute("aria-invalid");
    }
  };

  WikiPlayer.prototype.setSpeedError = function (msg) {
    var inp = this.ui.speedInput;
    if (this.ui.speedHint) this.ui.speedHint.textContent = msg || "";
    if (!inp) return;
    if (msg) {
      inp.classList.add("invalid");
      inp.setAttribute("aria-invalid", "true");
    } else {
      inp.classList.remove("invalid");
      inp.removeAttribute("aria-invalid");
    }
  };

  WikiPlayer.prototype.markSpeedChips = function (rate) {
    var box = this.ui.speedChips;
    if (!box) return;
    var r = rate == null ? this.speed : Number(rate);
    var btns = box.querySelectorAll("[data-rate]");
    for (var i = 0; i < btns.length; i++) {
      var on = Math.abs(Number(btns[i].dataset.rate) - r) < 1e-9;
      btns[i].classList.toggle("active", on);
      btns[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
  };

  /* Feldwert anwenden. mode:
   *   "commit" – OK/Enter: gültig + im Bereich -> anwenden + schließen
   *   "blur"   – focusout: gültig -> anwenden (kein Fehler, kein Schließen);
   *              ungültig -> Feld auf aktuelle Rate zurücksetzen
   * Geklemmte Werte (z. B. "5" -> 3) werden angewendet, das Popover bleibt
   * mit Hinweis offen, damit die Begrenzung sichtbar ist. */
  WikiPlayer.prototype.applySpeedField = function (mode) {
    var inp = this.ui.speedInput;
    if (!inp) return false;
    var raw = parseNum(inp.value);
    if (raw == null) {
      if (mode === "blur") {
        this.setSpeedField(this.speed);
        this.clearSpeedError();
        this.markSpeedChips(this.speed);
      } else {
        this.setSpeedError("Bitte eine Zahl zwischen 0,5 und 3,0 eingeben.");
      }
      return false;
    }
    var clamped = raw < SPEED_MIN || raw > SPEED_MAX;
    var r = round2(clampNum(raw, SPEED_MIN, SPEED_MAX));
    this.setSpeed(r, true);
    this.setSpeedField(r);
    this.markSpeedChips(r);
    if (clamped) {
      this.setSpeedError("Begrenzt auf " + fmtRate(r) + "× (" + fmtRate(SPEED_MIN) + "–" + fmtRate(SPEED_MAX) + ").");
      return true;
    }
    this.clearSpeedError();
    if (mode === "commit") this.closeSpeedMenu();
    return true;
  };

  /* "−"/"+" : ±0,05 vom aktuellen Feldwert (bzw. von der Rate), geklemmt. */
  WikiPlayer.prototype.stepSpeed = function (dir) {
    var inp = this.ui.speedInput;
    var v = inp ? parseNum(inp.value) : null;
    if (v == null) v = this.speed;
    var r = round2(clampNum(v + dir * SPEED_STEP, SPEED_MIN, SPEED_MAX));
    this.setSpeed(r, true);
    this.setSpeedField(r);
    this.markSpeedChips(r);
    this.clearSpeedError();
    return r;
  };

  WikiPlayer.prototype.applySpeedChip = function (rate) {
    var r = round2(clampNum(Number(rate), SPEED_MIN, SPEED_MAX));
    this.setSpeed(r, true);
    this.setSpeedField(r);
    this.markSpeedChips(r);
    this.clearSpeedError();
    this.closeSpeedMenu();
  };

  WikiPlayer.prototype.toggleSpeedMenu = function () {
    if (this._pop === "speed") this.closeSpeedMenu();
    else this.openSpeedMenu();
  };

  WikiPlayer.prototype.openSpeedMenu = function () {
    var el = this.ui.speedMenu;
    if (!el) return;
    this.closePop("sleep");
    this.closeChapters();
    el.hidden = false;
    this._pop = "speed";
    if (this.ui.speed) this.ui.speed.setAttribute("aria-expanded", "true");
    this.setSpeedField(this.speed);
    this.clearSpeedError();
    this.markSpeedChips(this.speed);
  };

  WikiPlayer.prototype.closeSpeedMenu = function () {
    this.closePop("speed");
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
      totalMin: Math.round(m * 100) / 100,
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
      this.renderSleepMenu();
      return;
    }
    var rest = this.sleepRemainingMs();
    var mins = Math.max(1, Math.ceil(rest / 60000));
    b.textContent = "⏱ " + mins + " min";
    b.setAttribute("aria-label", "Sleep-Timer: noch " + mins + " Minuten – tippen zum Ändern");
    b.classList.add("active");
    this.renderSleepMenu();
  };

  /* Chip der laufenden Gesamtzeit markieren (nur bei Preset-Werten). */
  WikiPlayer.prototype.markSleepChips = function (minutes) {
    var box = this.ui.sleepChips;
    if (!box) return;
    var btns = box.querySelectorAll("[data-min]");
    for (var i = 0; i < btns.length; i++) {
      var on = minutes != null && Math.abs(Number(btns[i].dataset.min) - Number(minutes)) < 0.01;
      btns[i].classList.toggle("active", on);
      btns[i].setAttribute("aria-pressed", on ? "true" : "false");
    }
  };

  /* Popover-Inhalt an den Timer-Zustand anpassen (läuft / Ende / "Aus"). */
  WikiPlayer.prototype.renderSleepMenu = function () {
    var el = this.ui.sleepMenu;
    if (!el || el.hidden) return;
    var st = this._sleep;
    if (this.ui.sleepOff) this.ui.sleepOff.hidden = !st;
    var status = this.ui.sleepStatus;
    if (status) {
      if (st) {
        var rest = this.sleepRemainingMs();
        var mins = Math.max(1, Math.ceil(rest / 60000));
        status.textContent = (st.fading ? "läuft · fadet aus" : "läuft · noch " + mins + " min") +
          " · Ende " + fmtClock(st.endAt);
      } else {
        status.textContent = "";
      }
    }
    this.markSleepChips(st ? st.totalMin : null);
  };

  WikiPlayer.prototype.toggleSleepMenu = function () {
    if (this._pop === "sleep") this.closeSleepMenu();
    else this.openSleepMenu();
  };

  WikiPlayer.prototype.openSleepMenu = function () {
    var el = this.ui.sleepMenu;
    if (!el) return;
    this.closePop("speed");
    this.closeChapters();
    el.hidden = false;
    this._pop = "sleep";
    if (this.ui.sleep) this.ui.sleep.setAttribute("aria-expanded", "true");
    this.setSleepHint("");
    if (this.ui.sleepInput) {
      this.ui.sleepInput.value = "";
      this.ui.sleepInput.classList.remove("invalid");
      this.ui.sleepInput.removeAttribute("aria-invalid");
    }
    this.renderSleepMenu();
  };

  WikiPlayer.prototype.closeSleepMenu = function () {
    this.closePop("sleep");
  };

  /* Ein einzelnes Popover schließen (Name "speed" | "sleep"). */
  WikiPlayer.prototype.closePop = function (which) {
    if (which === "speed") {
      if (this.ui.speedMenu) this.ui.speedMenu.hidden = true;
      if (this.ui.speed) this.ui.speed.setAttribute("aria-expanded", "false");
      this.clearSpeedError();
    } else if (which === "sleep") {
      if (this.ui.sleepMenu) this.ui.sleepMenu.hidden = true;
      if (this.ui.sleep) this.ui.sleep.setAttribute("aria-expanded", "false");
      this.setSleepHint("");
    }
    if (this._pop === which) this._pop = null;
  };

  WikiPlayer.prototype.closePops = function () {
    this.closePop("speed");
    this.closePop("sleep");
  };

  WikiPlayer.prototype.setSleepHint = function (msg) {
    if (this.ui.sleepHint) this.ui.sleepHint.textContent = msg || "";
  };

  /* "Starten" / Chip / Enter im Timer-Popover: Minuten aus dem Feld (oder
   * als Wert übergeben) starten. Geklemmte Werte (0,5…600) werden
   * angewendet und mit Hinweis quittiert; das Popover bleibt dann offen. */
  WikiPlayer.prototype.startSleepFromMenu = function (value) {
    var inp = this.ui.sleepInput;
    var raw = value != null ? Number(value) : parseNum(inp ? inp.value : "");
    if (raw == null || !isFinite(raw) || raw <= 0) {
      this.setSleepHint("Bitte Minuten eingeben (0,5 bis 600).");
      if (inp) {
        inp.classList.add("invalid");
        inp.setAttribute("aria-invalid", "true");
      }
      return false;
    }
    var clamped = raw < SLEEP_MIN || raw > SLEEP_MAX;
    var m = round2(clampNum(raw, SLEEP_MIN, SLEEP_MAX));
    if (inp) {
      inp.value = String(m);
      inp.classList.remove("invalid");
      inp.removeAttribute("aria-invalid");
    }
    this.startSleepTimer(m, { fadeSeconds: SLEEP_FADE });
    if (clamped) {
      this.setSleepHint("Begrenzt auf " + String(m) + " Minuten.");
      this.renderSleepMenu();
      return true;
    }
    this.setSleepHint("");
    this.closeSleepMenu();
    return true;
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
    var self = this;
    var scroll = el.scrollTop;
    el.innerHTML = this.chapters.map(function (c) {
      var active = cur && cur.key === c.key;
      var busy = !!self.resynthing[String(c.key)];
      return '<div class="ch-row">' +
        '<button type="button" class="ch-item' + (active ? " active" : "") + '" data-start="' + c.start + '">' +
        '<span class="ch-head">' + escHtml(c.heading) + "</span>" +
        '<span class="ch-meta">' + fmtSec(c.dur) + " · " + c.count + " Seg.</span></button>" +
        '<button type="button" class="ch-regen' + (busy ? " busy" : "") + '" data-regen="' + escHtml(c.key) + '"' +
        (busy ? " disabled" : "") +
        ' title="Kapitel neu erzeugen" aria-label="Kapitel „' + escHtml(c.heading) + '“ neu erzeugen">' +
        (busy ? "…" : "↻") + "</button></div>";
    }).join("");
    el.scrollTop = scroll;
    this.updateChapterHighlight();
  };

  /* Kapitel neu erzeugen: die Anfrage selbst (Bestätigung, POST, Polling)
   * erledigt der Callback onResynth der App; der Player merkt sich nur,
   * welche Kapitel gerade in Arbeit sind. */
  WikiPlayer.prototype.requestResynth = function (sectionIdx) {
    var key = String(sectionIdx);
    if (this.resynthing[key]) return;
    if (typeof this.onResynth !== "function") return;
    var chapter = null;
    for (var i = 0; i < this.chapters.length; i++) {
      if (String(this.chapters[i].key) === key) { chapter = this.chapters[i]; break; }
    }
    this.onResynth(Number(sectionIdx), chapter);
  };

  WikiPlayer.prototype.setResynthing = function (sectionIdx, on) {
    var key = String(sectionIdx);
    if (on) this.resynthing[key] = true;
    else delete this.resynthing[key];
    this.renderChapters();
  };

  /* Segmente nach einer Neu-Synthese übernehmen (Dateinamen/URLs haben sich
   * geändert). Läuft das aktuelle Segment noch auf einer alten URL, wird es
   * an derselben Position neu geladen; die Wiedergabe läuft weiter. */
  WikiPlayer.prototype.refreshSegments = function (segs) {
    if (!segs || !segs.length) return;
    var old = this.segments;
    var oldUrl = (old[this.idx] && old[this.idx].url) || "";
    var oldId = (old[this.idx] && old[this.idx].id) || null;
    var pos = this.audio.currentTime || 0;
    var playing = !this.audio.paused;
    this.segments = segs;
    this.totalCache = segs.reduce(function (sum, s) { return sum + (s.duration || 0); }, 0);
    if (this.idx >= segs.length) this.idx = segs.length - 1;
    this.buildChapters();
    var cur = this.segments[this.idx];
    if (cur && cur.id !== oldId) {
      /* Segmentanzahl/Reihenfolge verschoben: gleicher Index, neue Datei. */
      oldUrl = "";
    }
    if (cur && cur.url !== oldUrl && this.loadedId === oldId) {
      var maxDur = cur.duration || 0;
      if (maxDur > 0 && pos > maxDur - 0.3) pos = 0;
      this.pendingSeek = pos;
      this.loadSegment(this.idx, false, true);
      if (playing) this.play();
    }
    this.updateUI();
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
