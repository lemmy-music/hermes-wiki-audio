/*
 * app.js – Routing, Startseite, Artikel-Ansicht, Hörbuch-Anfragen.
 *
 * Klassisches Script (kein Modul, kein Build). Braucht config.js, api.js, player.js.
 */
(function () {
  "use strict";

  var A = window.WikiApi;
  var esc = A.esc;
  var fmt = A.fmtTime;
  var $ = function (id) { return document.getElementById(id); };

  var els = {
    home: $("view-home"),
    article: $("view-article"),
    form: $("prepareForm"),
    q: $("q"),
    lang: $("lang"),
    voice: $("voice"),
    prepareBtn: $("prepareBtn"),
    homeHint: $("homeHint"),
    renderList: $("renderList"),
    refreshList: $("refreshList"),
    cfgInfo: $("cfgInfo"),
    artTitle: $("artTitle"),
    artLang: $("artLang"),
    artWikiLink: $("artWikiLink"),
    abPanel: $("abPanel"),
    abToggle: $("abToggle"),
    abBadge: $("abBadge"),
    abVoice: $("abVoice"),
    abVoiceHint: $("abVoiceHint"),
    abBody: $("abBody"),
    content: $("content"),
    player: $("player"),
  };

  var state = {
    token: 0,
    contentToken: 0,
    view: "home",
    route: null,
    info: null,
    articleRec: null,
    // Aktive Stimme für DIESEN Artikel (Panel-Select) – unabhängig von der
    // Nutzer-Präferenz in localStorage/Home-Select (A.voiceKey()).
    voice: null,
    // true, sobald der Nutzer im Panel explizit umgeschaltet hat: dann darf
    // die Auto-Erkennung („nur ein Render in der anderen Stimme“) nicht mehr
    // zurück springen. Wird bei jedem openArticle zurückgesetzt.
    voiceChosen: false,
    render: null,
    segments: [],
    player: null,
    pollTimer: null,
    pollErrorShown: false,
    rerenderWatches: {},
    listTimer: null,
    listHTML: "",
    panelOpen: true,
  };

  /* ================================================================== */
  /* Routing                                                             */
  /* ================================================================== */
  function parseRoute() {
    var h = location.hash || "#/";
    if (h.charAt(0) === "#") h = h.slice(1);
    var frag = "";
    var hi = h.indexOf("#");
    if (hi >= 0) { frag = h.slice(hi + 1); h = h.slice(0, hi); }
    var parts = h.split("/").filter(function (p) { return p !== ""; });
    if (parts[0] === "a" && parts.length >= 3) {
      var lang = A.sanitizeLang(parts[1]);
      var title = "";
      try { title = decodeURIComponent(parts.slice(2).join("/")); }
      catch (e) { title = parts.slice(2).join("/"); }
      title = title.replace(/_/g, " ").trim();
      if (title) return { view: "article", lang: lang, title: title, frag: frag };
    }
    return { view: "home", frag: "" };
  }

  function route() {
    var r = parseRoute();
    if (r.view === "article") {
      if (state.view === "article" && state.route &&
          state.route.lang === r.lang && state.route.title === r.title) {
        scrollToFragment(r.frag);
        return;
      }
      openArticle(r.lang, r.title, r.frag);
    } else {
      showHome();
    }
  }

  /* ================================================================== */
  /* Startseite                                                          */
  /* ================================================================== */
  function showHome() {
    state.token += 1;
    state.contentToken += 1;
    state.view = "home";
    state.route = null;
    state.info = null;
    state.articleRec = null;
    state.render = null;
    stopPolling();
    stopPlayer();
    if (els.article) els.article.hidden = true;
    if (els.home) els.home.hidden = false;
    document.title = "Wiki-Audio";
    window.scrollTo(0, 0);
    loadRenderList(false);
  }

  function updateHomeHint() {
    var v = els.voice.value;
    els.homeHint.textContent = v === "qualitaet"
      ? "Qualität (Erzähler) läuft auf CPU: ein längerer Artikel braucht 1–3 Stunden Vorbereitung – der Worker arbeitet im Hintergrund weiter."
      : "Schnell (Piper) ist in Sekunden bis wenigen Minuten fertig (ca. 1,5 s pro Abschnitt).";
  }

  async function onHomeSubmit(ev) {
    if (ev) ev.preventDefault();
    var parsed = parseWikiInput(els.q.value, els.lang.value);
    if (!parsed) {
      A.showError("Bitte eine Wikipedia-URL oder einen Artikeltitel eingeben.");
      return;
    }
    var voice = els.voice.value;
    // Ausdrückliche Anfrage von der Startseite: das ist die Präferenz für
    // neue Anfragen (der Artikel übernimmt sie als Startwert).
    A.setVoiceKey(voice);
    var oldLabel = els.prepareBtn.textContent;
    els.prepareBtn.disabled = true;
    els.prepareBtn.textContent = "… wird vorbereitet";
    try {
      var info = await A.wikiResolve(parsed.lang, parsed.title);
      if (info.disambiguation) {
        A.showError("„" + info.title + "“ ist eine Begriffsklärungsseite – bitte einen konkreten Artikel wählen.");
        return;
      }
      var artRec = await A.upsertArticle({
        lang: info.lang, pageId: info.pageId, title: info.title, url: info.url,
      });
      // Erst nachsehen, ob es schon einen Render gibt: ein zweiter Render mit
      // revision 0 kollidiert sonst später im Worker mit UNIQUE(article, revision, voice).
      var existing = await A.findRender(artRec.id, voice);
      if (existing && existing.status !== "failed") {
        A.showInfo("Für diesen Artikel gibt es schon ein Hörbuch – wird geöffnet.");
      } else {
        var zero = existing ? await A.findRevZero(artRec.id, voice) : null;
        if (zero) {
          A.showInfo("Hörbuch ist fehlgeschlagen – Details auf der Artikelseite.");
        } else {
          try {
            await A.createRender(artRec.id, voice);
          } catch (e) {
            if (e.status !== 400) throw e; // 400 = existiert schon (Race), Artikel-Seite zeigt es an
          }
        }
      }
      els.q.value = "";
      var target = "#/a/" + encodeURIComponent(info.lang) + "/" + encodeURIComponent(info.title);
      if (location.hash === target) route();
      else location.hash = target;
    } catch (e) {
      A.showError("Vorbereiten fehlgeschlagen: " + e.message);
    } finally {
      els.prepareBtn.disabled = false;
      els.prepareBtn.textContent = oldLabel;
    }
  }

  /* --------------------------- Hörbuchliste ------------------------- */
  function relTime(iso) {
    if (!iso) return "";
    var d = new Date(String(iso).replace(" ", "T"));
    if (isNaN(d.getTime())) return "";
    var diff = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
    if (diff < 60) return "gerade eben";
    if (diff < 3600) return "vor " + Math.round(diff / 60) + " Min.";
    if (diff < 86400) return "vor " + Math.round(diff / 3600) + " Std.";
    if (diff < 86400 * 30) return "vor " + Math.round(diff / 86400) + " Tagen";
    return d.toLocaleDateString("de-DE");
  }

  function statusLabel(s) {
    return {
      queued: "In Warteschlange",
      fetching: "Lädt Artikel",
      rendering: "Erzeugt Audio",
      ready: "Fertig",
      failed: "Fehlgeschlagen",
    }[s] || s || "?";
  }

  function statusClass(s) {
    return {
      queued: "warn", fetching: "info", rendering: "info", ready: "ok", failed: "err",
    }[s] || "";
  }

  function renderItemHTML(r) {
    var art = (r.expand && r.expand.article) || {};
    var title = art.title || "Unbekannter Artikel";
    var status = r.status || "queued";
    var link = (art.lang && art.title)
      ? "#/a/" + encodeURIComponent(art.lang) + "/" + encodeURIComponent(art.title)
      : "#/";
    var meta = [];
    if (art.lang) meta.push('<span class="chip">' + esc(art.lang) + "</span>");
    meta.push('<span class="badge ' + statusClass(status) + '">' + esc(statusLabel(status)) + "</span>");
    meta.push('<span class="muted">' + esc(A.voiceLabel(r.voice)) + "</span>");
    if (Number(r.duration_sec)) meta.push('<span class="num">' + fmt(r.duration_sec) + "</span>");
    if (Number(r.segment_count)) meta.push('<span class="num">' + Number(r.segment_count) + " Seg.</span>");
    meta.push('<span class="muted">' + esc(relTime(r.updated)) + "</span>");
    var item = '<a class="render-item" href="' + link + '">' +
      '<div class="ri-title">' + esc(title) + "</div>" +
      '<div class="ri-meta">' + meta.join("") + "</div></a>";
    // Nur fehlgeschlagene Renders dürfen gelöscht werden (PB deleteRule
    // 'status = "failed"'). Der Button liegt NEBEN dem Link, damit ein Klick
    // nicht navigiert.
    if (status === "failed") {
      return '<div class="render-item-wrap">' + item +
        '<button type="button" class="ri-del" data-render-id="' + esc(r.id) +
        '" data-title="' + esc(title) + '" title="Fehlgeschlagenen Render entfernen" ' +
        'aria-label="Fehlgeschlagenen Render entfernen">🗑</button></div>';
    }
    return item;
  }

  async function deleteRenderFromList(btn) {
    var id = btn.getAttribute("data-render-id");
    if (!id) return;
    btn.disabled = true;
    try {
      await A.pbDelete("wiki_renders", id);
    } catch (e) {
      A.showError("Eintrag entfernen fehlgeschlagen: " + e.message);
      btn.disabled = false;
      return;
    }
    state.listHTML = "";
    loadRenderList(false);
  }

  async function loadRenderList(silent) {
    if (state.listTimer) { clearTimeout(state.listTimer); state.listTimer = null; }
    if (!silent) els.renderList.innerHTML = '<p class="muted">lade …</p>';
    var j;
    try {
      j = await A.pbList("wiki_renders", { perPage: 50, sort: "-updated", expand: "article" });
    } catch (e) {
      A.showError("Hörbuchliste: " + e.message);
      if (!silent) els.renderList.innerHTML = '<p class="err">Liste konnte nicht geladen werden: ' + esc(e.message) + "</p>";
      return;
    }
    if (state.view !== "home") return;
    var items = j.items || [];
    var html = items.length
      ? items.map(renderItemHTML).join("")
      : '<p class="muted">Noch keine Hörbücher. Oben einen Artikel eingeben und „Als Hörbuch vorbereiten“ antippen.</p>';
    // Beim sichtbaren (nicht-silent) Laden immer schreiben: oben wurde der
    // Platzhalter „lade …“ gesetzt, der sonst stehen bleibt, wenn das HTML
    // identisch mit dem letzten Stand ist (z. B. nach Zurück-Navigation).
    if (!silent || html !== state.listHTML) {
      els.renderList.innerHTML = html;
      state.listHTML = html;
    }
    var active = items.some(function (r) { return r.status !== "ready" && r.status !== "failed"; });
    if (active) {
      state.listTimer = setTimeout(function () {
        if (state.view === "home") loadRenderList(true);
      }, 5000);
    }
  }

  /* --------------------------- Eingabe-Parsing ---------------------- */
  function parseWikiInput(raw, fallbackLang) {
    var s = String(raw || "").trim();
    if (!s) return null;
    if (/^[a-z0-9-]+(\.m)?\.wikipedia\.org\//i.test(s)) s = "https://" + s;
    if (/^https?:\/\//i.test(s)) {
      var u;
      try { u = new URL(s); } catch (e) { return null; }
      var host = String(u.hostname || "").toLowerCase();
      var hm = host.match(/^([a-z0-9-]+)(?:\.m)?\.wikipedia\.org$/);
      if (!hm) return null;
      var lang = hm[1];
      var title = "";
      try {
        if (u.pathname.indexOf("/wiki/") === 0) {
          title = decodeURIComponent(u.pathname.slice(6));
        } else if (u.pathname.indexOf("/w/index.php") === 0 || u.pathname.indexOf("/index.php") === 0) {
          title = u.searchParams.get("title") || "";
        } else {
          var segs = u.pathname.split("/").filter(Boolean);
          if (segs.length) title = decodeURIComponent(segs[segs.length - 1]);
        }
      } catch (e) { title = ""; }
      title = title.replace(/_/g, " ").trim();
      if (!title) return null;
      return { lang: A.sanitizeLang(lang), title: title };
    }
    var m = s.match(/^([a-z]{2,3}):(.+)$/i);
    if (m) return { lang: A.sanitizeLang(m[1]), title: m[2].replace(/_/g, " ").trim() };
    return { lang: A.sanitizeLang(fallbackLang || "de"), title: s.replace(/_/g, " ") };
  }

  /* ================================================================== */
  /* Artikel-Ansicht                                                     */
  /* ================================================================== */
  function setPanelHTML(html) {
    els.abBody.innerHTML = html;
  }

  function setBadge(text, cls) {
    els.abBadge.textContent = text;
    els.abBadge.className = "badge" + (cls ? " " + cls : "");
  }

  function togglePanel() {
    state.panelOpen = !state.panelOpen;
    els.abPanel.classList.toggle("collapsed", !state.panelOpen);
    els.abToggle.setAttribute("aria-expanded", String(state.panelOpen));
    els.abToggle.textContent = state.panelOpen ? "⌃" : "⌄";
  }

  async function openArticle(lang, title, frag) {
    var token = ++state.token;
    state.contentToken += 1;
    state.view = "article";
    state.route = { lang: lang, title: title };
    state.info = null;
    state.articleRec = null;
    // Neuer Artikel = neue Stimmen-Entscheidung: Präferenz als Startwert,
    // Auto-Erkennung wieder erlaubt.
    state.voice = A.voiceKey();
    state.voiceChosen = false;
    state.render = null;
    stopPolling();
    stopPlayer();

    els.home.hidden = true;
    els.article.hidden = false;
    els.artTitle.textContent = title;
    els.artLang.textContent = lang;
    els.artWikiLink.href = "https://" + lang + ".wikipedia.org/wiki/" + encodeURIComponent(title.replace(/ /g, "_"));
    els.content.innerHTML = '<p class="muted">Lade Artikel …</p>';
    setPanelHTML('<p class="muted">Lade …</p>');
    setBadge("…", "");
    window.scrollTo(0, 0);

    var info;
    try {
      info = await A.wikiResolve(lang, title);
    } catch (e) {
      if (token !== state.token) return;
      A.showError(e.message);
      els.content.innerHTML = '<p class="err">' + esc(e.message) + "</p>" +
        '<p><a href="#/">← Zur Startseite</a></p>';
      setPanelHTML('<p class="err">Artikel konnte nicht geladen werden.</p>');
      setBadge("Fehler", "err");
      return;
    }
    if (token !== state.token) return;

    state.info = info;
    els.artTitle.textContent = info.title;
    els.artLang.textContent = info.lang;
    els.artWikiLink.href = info.url;
    document.title = info.title + " · Wiki-Audio";
    if (info.title !== title) {
      var newHash = "#/a/" + encodeURIComponent(info.lang) + "/" + encodeURIComponent(info.title);
      try { history.replaceState(null, "", newHash); } catch (e) { /* egal */ }
      state.route = { lang: info.lang, title: info.title };
    }
    if (info.disambiguation) {
      A.showInfo("Begriffsklärungsseite – bitte einen konkreten Artikel wählen.");
    }
    loadContent(info, token, frag);
    loadRenderFlow(info, token);
  }

  /* --------------------------- Artikeltext -------------------------- */
  var META_PREFIX = /^(datei|file|bild|image|kategorie|category|spezial|special|wikipedia|wp|hilfe|help|portal|diskussion|talk|benutzer|user|benutzerin|vorlage|template|modul|module|mediawiki|medien|media)\s*:/i;

  function internalFromTitle(raw, lang, baseHash) {
    var titlePart = raw || "";
    var frag = "";
    var hi = titlePart.indexOf("#");
    if (hi >= 0) { frag = titlePart.slice(hi); titlePart = titlePart.slice(0, hi); }
    var title;
    try { title = decodeURIComponent(titlePart).replace(/_/g, " ").trim(); }
    catch (e) { title = titlePart.replace(/_/g, " ").trim(); }
    if (!title) return null;
    if (META_PREFIX.test(title)) {
      return {
        internal: false,
        href: "https://" + lang + ".wikipedia.org/wiki/" + encodeURIComponent(title.replace(/ /g, "_")) + frag,
      };
    }
    return {
      internal: true,
      href: "#/a/" + encodeURIComponent(lang) + "/" + encodeURIComponent(title) + frag,
    };
  }

  function rewriteLink(href, lang, baseHash, isFileLink) {
    var h = String(href || "").trim();
    if (!h) return null;
    if (/^javascript:/i.test(h)) return null;
    if (h.charAt(0) === "#") return { internal: true, href: baseHash + h };

    if (isFileLink) {
      if (h.indexOf("//") === 0) h = "https:" + h;
      else if (h.charAt(0) === "/") h = "https://" + lang + ".wikipedia.org" + h;
      else if (!/^https?:\/\//i.test(h)) h = "https://" + lang + ".wikipedia.org/wiki/" + h;
      return { internal: false, href: h };
    }
    if (h.indexOf("/wiki/") === 0) return internalFromTitle(h.slice(6), lang, baseHash);
    if (h.indexOf("/w/index.php") === 0 || h.indexOf("/index.php") === 0) {
      var qpart = h.indexOf("?") >= 0 ? h.slice(h.indexOf("?") + 1) : "";
      var params = new URLSearchParams(qpart);
      var t = params.get("title");
      if (t) return internalFromTitle(t, lang, baseHash);
      return { internal: false, href: "https://" + lang + ".wikipedia.org" + h };
    }
    if (h.indexOf("./") === 0) return internalFromTitle(h.slice(2), lang, baseHash);
    if (h.indexOf("//") === 0) h = "https:" + h;
    if (/^https?:\/\//i.test(h)) {
      var m = h.match(/^https?:\/\/([a-z0-9-]+)(?:\.m)?\.wikipedia\.org\/wiki\/([^?#]+)([?#].*)?$/i);
      if (m && m[1].toLowerCase() === lang) {
        return internalFromTitle(m[2], lang, baseHash);
      }
      return { internal: false, href: h };
    }
    return { internal: false, href: h };
  }

  function prepareContent(html, lang, baseHash) {
    var doc = new DOMParser().parseFromString(html, "text/html");
    var body = doc.body;
    if (!body) return null;

    body.querySelectorAll("script,style,link,meta,base,iframe,object,embed,form,input,button,select,textarea,audio,video,noscript").forEach(function (n) {
      n.remove();
    });
    body.querySelectorAll(".mw-editsection, .mw-jump-link, .printfooter, #toc, .toc, .mw-empty-elt").forEach(function (n) {
      n.remove();
    });

    /* Event-Handler und javascript:-URLs entfernen */
    body.querySelectorAll("*").forEach(function (el) {
      var attrs = Array.prototype.slice.call(el.attributes || []);
      attrs.forEach(function (attr) {
        var name = attr.name.toLowerCase();
        var val = attr.value || "";
        if (name.indexOf("on") === 0) { el.removeAttribute(attr.name); return; }
        if ((name === "href" || name === "src" || name === "xlink:href") && /^\s*javascript:/i.test(val)) {
          el.removeAttribute(attr.name);
        }
      });
    });

    /* Links umschreiben */
    body.querySelectorAll("a[href]").forEach(function (a) {
      var raw = a.getAttribute("href");
      var onlyImage = a.querySelector("img") !== null && String(a.textContent || "").trim() === "";
      var isFile = onlyImage || a.classList.contains("image") || a.classList.contains("mw-file-description");
      var out = rewriteLink(raw, lang, baseHash, isFile);
      if (!out) { a.removeAttribute("href"); return; }
      if (out.internal) {
        a.setAttribute("href", out.href);
        a.removeAttribute("target");
        a.removeAttribute("rel");
      } else {
        a.setAttribute("href", out.href);
        a.setAttribute("target", "_blank");
        a.setAttribute("rel", "noopener noreferrer");
      }
    });

    /* Bilder: protocol-relative -> https (Wikipedia liefert upload./thumb.wikimedia.org), lazy loading */
    body.querySelectorAll("img").forEach(function (img) {
      ["src", "srcset"].forEach(function (k) {
        var v = img.getAttribute(k);
        if (!v) return;
        img.setAttribute(k, v.replace(/(^|,\s*)\/\/(?=[a-z0-9.-]*wikimedia\.org)/gi, "$1https://"));
      });
      img.setAttribute("loading", "lazy");
      img.setAttribute("decoding", "async");
    });

    /* Tabellen horizontal scrollbar machen */
    body.querySelectorAll("table").forEach(function (t) {
      var parent = t.parentElement;
      if (parent && parent.classList.contains("table-scroll")) return;
      var wrap = doc.createElement("div");
      wrap.className = "table-scroll";
      if (t.parentNode) {
        t.parentNode.insertBefore(wrap, t);
        wrap.appendChild(t);
      }
    });

    var frag = document.createDocumentFragment();
    while (body.firstChild) frag.appendChild(document.adoptNode(body.firstChild));
    return frag;
  }

  async function loadContent(info, token, frag) {
    var ctoken = ++state.contentToken;
    try {
      var html = await A.wikiContent(info.lang, info.pageId);
      if (token !== state.token || ctoken !== state.contentToken) return;
      var baseHash = "#/a/" + encodeURIComponent(info.lang) + "/" + encodeURIComponent(info.title);
      var fragment = prepareContent(html, info.lang, baseHash);
      if (!fragment) throw new Error("Inhalt konnte nicht verarbeitet werden");
      els.content.innerHTML = "";
      els.content.appendChild(fragment);
      if (frag) setTimeout(function () { scrollToFragment(frag); }, 80);
    } catch (e) {
      if (token !== state.token || ctoken !== state.contentToken) return;
      A.showError("Artikeltext: " + e.message);
      els.content.innerHTML = '<p class="err">Artikeltext konnte nicht geladen werden: ' + esc(e.message) + "</p>";
    }
  }

  function scrollToFragment(frag) {
    if (!frag) return;
    var candidates = [frag];
    try { candidates.push(decodeURIComponent(frag)); } catch (e) { /* egal */ }
    candidates.push(frag.replace(/ /g, "_"));
    var nodes = els.content.querySelectorAll("[id]");
    for (var c = 0; c < candidates.length; c++) {
      for (var i = 0; i < nodes.length; i++) {
        if (nodes[i].id === candidates[c]) {
          if (nodes[i].scrollIntoView) nodes[i].scrollIntoView({ block: "start" });
          return;
        }
      }
    }
  }

  /* ================================================================== */
  /* Hörbuch-Status / -Steuerung                                         */
  /* ================================================================== */
  async function loadRenderFlow(info, token) {
    // Aktive Stimme des Artikels (nicht die Präferenz aus localStorage).
    var voice = state.voice || A.voiceKey();
    state.voice = voice;
    els.abVoice.value = voice;
    updateAbVoiceHint();
    try {
      var artRec = await A.findArticle(info.lang, info.pageId);
      if (token !== state.token) return;
      state.articleRec = artRec;
      state.render = null;
      if (!artRec) {
        renderPanelPrepare(info, token, voice);
        return;
      }
      var render = await A.findRender(artRec.id, voice);
      if (token !== state.token) return;
      if (!render && !state.voiceChosen) {
        // Gibt es den Render nur in der anderen Stimme? Dann für DIESEN
        // Artikel dorthin umschalten, statt fälschlich „vorbereiten“
        // anzubieten. Die Nutzer-Präferenz (localStorage/Home-Select) bleibt
        // unangetastet – und sobald der Nutzer im Panel umgeschaltet hat
        // (state.voiceChosen), findet diese Erkennung nicht mehr statt.
        // Existiert die Präferenz-Stimme gar nicht, aber der Artikel hat
        // Renders in mehreren Stimmen, gewinnt „qualitaet" (Tie-Break).
        var picked = null;
        try {
          var others = await A.pbList("wiki_renders", {
            filter: 'article="' + artRec.id + '"',
            sort: "-updated",
            perPage: 20,
          });
          if (token !== state.token) return;
          var items = (others && others.items) || [];
          var voices = {};
          items.forEach(function (r) { if (r.voice) voices[r.voice] = true; });
          var keys = Object.keys(voices);
          if (keys.length && keys.indexOf(voice) === -1) {
            if (keys.indexOf("qualitaet") !== -1) picked = "qualitaet";
            else if (keys.length === 1) picked = keys[0];
          }
          if (picked) {
            for (var i = 0; i < items.length; i++) {
              if (items[i].voice === picked) { render = items[i]; break; }
            }
          }
        } catch (e) { /* Auto-Umschalten ist nur ein Komfort-Feature */ }
        if (token !== state.token) return;
        if (picked) {
          voice = picked;
          state.voice = picked;
          els.abVoice.value = picked;
          updateAbVoiceHint();
        }
      }
      state.render = render;
      await applyRender(info, token);
    } catch (e) {
      if (token !== state.token) return;
      A.showError("Hörbuch-Status: " + e.message);
      setBadge("Fehler", "err");
      setPanelHTML('<p class="err">Status konnte nicht geladen werden: ' + esc(e.message) + "</p>" +
        '<div class="ab-actions"><button type="button" id="abReload">↻ Erneut laden</button></div>');
      var b = $("abReload");
      if (b) b.onclick = function () { loadRenderFlow(info, token); };
    }
  }

  function updateAbVoiceHint() {
    if (!els.abVoiceHint) return;
    var v = els.abVoice ? els.abVoice.value : A.voiceKey();
    els.abVoiceHint.textContent = v === "qualitaet"
      ? "Qualität (Erzähler) – 1–3 h auf CPU"
      : "Schnell (Piper) – Sekunden bis Minuten";
  }

  async function applyRender(info, token) {
    var r = state.render;
    var voice = state.voice || A.voiceKey();
    if (!r) {
      renderPanelPrepare(info, token, voice);
      return;
    }
    var status = r.status || "queued";
    setBadge(statusLabel(status), statusClass(status));

    if (status === "failed") {
      stopPolling();
      await renderPanelFailed(info, token, r);
      return;
    }
    if (status === "ready") {
      stopPolling();
      try {
        if (!state.player || state.player.renderId !== r.id || !state.player.segments.length) {
          await loadSegments(info, token, r);
        }
      } catch (e) {
        if (token !== state.token) return;
        A.showError("Segmente: " + e.message);
      }
      resumeRerenders(r.id);
      renderPanelReady(info, token, r);
      return;
    }

    /* queued / fetching / rendering */
    renderPanelProgress(info, token, r);
    try {
      await loadSegments(info, token, r);
    } catch (e) {
      if (token !== state.token) return;
      A.showError("Segmente: " + e.message);
    }
    /* Panel-Text auffrischen, falls inzwischen Segmente eingetroffen sind */
    renderPanelProgress(info, token, state.render || r);
    resumeRerenders(r.id);
    startPolling(info, token);
  }

  async function loadSegments(info, token, render) {
    var segs = await A.listSegments(render.id);
    if (token !== state.token) return;
    if (!segs.length) return;
    var p = ensurePlayer();
    if (p.renderId !== render.id) {
      p.reset();
      p.setRender(render.id, info.title);
      p.setSegments(segs);
      els.player.hidden = false;
      document.body.classList.add("has-player");
    } else if (p.segments.length !== segs.length) {
      p.setSegments(segs);
    }
    state.segments = segs;
  }

  /* ================================================================== */
  /* Kapitel neu erzeugen (wiki_rerenders)                               */
  /* ================================================================== */
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  /* Vom Player aufgerufen, wenn ein ↻-Knopf getippt wurde. */
  function requestResynth(sectionIdx, chapter) {
    var p = state.player;
    var render = state.render;
    if (!p || !render || p.renderId !== render.id) return Promise.resolve(false);
    var heading = (chapter && chapter.heading) || ("Kapitel " + (Number(sectionIdx) + 1));
    if (!window.confirm("Kapitel „" + heading + "“ neu erzeugen?")) return Promise.resolve(false);
    var token = state.token;
    var renderId = render.id;
    p.setResynthing(sectionIdx, true);
    A.showInfo("Kapitel „" + heading + "“ wird neu erzeugt …");
    return (async function () {
      var task = null;
      try {
        /* Läuft schon eine Anfrage für dieses Kapitel: wiederverwenden statt
         * doppelt anlegen (der Worker arbeitet strikt nacheinander). */
        task = await A.findPendingRerender(renderId, sectionIdx);
        if (!task) task = await A.createRerender(renderId, sectionIdx);
      } catch (e) {
        clearResynthing(renderId, sectionIdx);
        A.showError("Kapitel neu erzeugen: " + e.message);
        return false;
      }
      watchRerender(renderId, sectionIdx, task, token);
      return true;
    })();
  }

  function clearResynthing(renderId, sectionIdx) {
    if (state.player && state.player.renderId === renderId) {
      state.player.setResynthing(sectionIdx, false);
    }
  }

  /* Status der Anfrage verfolgen (alle 3 s, max. 5 min). */
  function watchRerender(renderId, sectionIdx, task, token) {
    if (!task || !task.id) return;
    if (state.rerenderWatches[task.id]) return;
    state.rerenderWatches[task.id] = true;
    (async function () {
      var deadline = Date.now() + 5 * 60 * 1000;
      var errors = 0;
      try {
        while (Date.now() < deadline) {
          await sleep(3000);
          if (token !== state.token) return;
          var rec;
          try {
            rec = await A.rerenderById(task.id);
            errors = 0;
          } catch (e) {
            if (++errors >= 3) throw e;
            continue;
          }
          if (rec.status === "done") {
            await rerenderDone(renderId, sectionIdx, rec);
            return;
          }
          if (rec.status === "failed") {
            rerenderFailed(renderId, sectionIdx, rec);
            return;
          }
        }
        rerenderFailed(renderId, sectionIdx,
          { error: "Zeitüberschreitung (5 min) – bitte später erneut versuchen" });
      } catch (e) {
        if (token === state.token) {
          clearResynthing(renderId, sectionIdx);
          A.showError("Kapitel neu erzeugen: " + e.message);
        }
      } finally {
        delete state.rerenderWatches[task.id];
      }
    })();
  }

  async function rerenderDone(renderId, sectionIdx, rec) {
    try {
      /* Dateinamen/URLs der Segmente haben sich geändert -> neu laden. */
      var segs = await A.listSegments(renderId);
      if (segs.length && state.player && state.player.renderId === renderId) {
        state.player.refreshSegments(segs);
        state.segments = segs;
      }
    } catch (e) {
      A.showError("Segmente neu laden: " + e.message);
    }
    clearResynthing(renderId, sectionIdx);
    A.showInfo("Kapitel neu erzeugt – Audio neu geladen");
  }

  function rerenderFailed(renderId, sectionIdx, rec) {
    clearResynthing(renderId, sectionIdx);
    var msg = (rec && rec.error) ? rec.error : "unbekannter Fehler";
    A.showError("Kapitel neu erzeugen fehlgeschlagen: " + msg);
  }

  /* Beim Öffnen eines Artikels: laufende Anfragen (queued/running) anzeigen
   * und weiter verfolgen. */
  async function resumeRerenders(renderId) {
    var p = state.player;
    if (!p || p.renderId !== renderId) return;
    var token = state.token;
    try {
      var items = await A.listPendingRerenders(renderId);
      if (token !== state.token) return;
      for (var i = 0; i < items.length; i++) {
        var t = items[i];
        var si = Number(t.section_idx) || 0;
        if (!state.player || state.player.renderId !== renderId) return;
        if (!state.player.resynthing[String(si)]) state.player.setResynthing(si, true);
        watchRerender(renderId, si, t, token);
      }
    } catch (e) { /* Komfort-Feature – Fehler hier nicht eskalieren */ }
  }

  function startPolling(info, token) {
    if (state.pollTimer) return;
    state.pollTimer = setInterval(async function () {
      if (token !== state.token) { stopPolling(); return; }
      if (!state.render) { stopPolling(); return; }
      try {
        var fresh = await A.renderById(state.render.id);
        if (token !== state.token) return;
        state.render = fresh;
        state.pollErrorShown = false;
        await applyRender(info, token);
      } catch (e) {
        if (!state.pollErrorShown) {
          state.pollErrorShown = true;
          A.showError("Statusabfrage: " + e.message);
        }
      }
    }, 3000);
  }

  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    state.pollErrorShown = false;
  }

  /* --------------------------- Panel-Zustände ----------------------- */
  function renderPanelPrepare(info, token, voice) {
    setBadge("Kein Hörbuch", "");
    if (info.disambiguation) {
      setBadge("Begriffsklärung", "warn");
      setPanelHTML('<p class="hint">„' + esc(info.title) + "“ ist eine Begriffsklärungsseite. " +
        "Bitte im Artikeltext oder auf der Startseite einen konkreten Artikel auswählen.</p>");
      return;
    }
    var hint = voice === "qualitaet"
      ? "Qualität (Erzähler) läuft auf CPU: ein längerer Artikel braucht 1–3 Stunden. Der Worker arbeitet im Hintergrund weiter – du kannst die Seite verlassen."
      : "Schnell (Piper) erzeugt das Hörbuch in Sekunden bis wenigen Minuten.";
    setPanelHTML(
      '<p class="hint">Für diesen Artikel gibt es noch kein Hörbuch mit <b>' + esc(A.voiceLabel(voice)) + "</b>.</p>" +
      '<div class="ab-actions"><button type="button" class="primary big ab-prepare" id="abPrepare">▶ Als Hörbuch vorbereiten</button></div>' +
      '<p class="hint">' + esc(hint) + "</p>"
    );
    var btn = $("abPrepare");
    if (btn) btn.onclick = function () { prepareCurrent(info, token, voice, btn); };
  }

  function renderPanelProgress(info, token, r) {
    var status = r.status || "queued";
    var label = status === "queued" ? "In der Warteschlange"
      : status === "fetching" ? "Artikel wird geladen"
      : "Audio wird erzeugt";
    var count = Number(r.segment_count) || 0;
    var live = (state.player && state.player.renderId === r.id) ? state.player.segments.length : 0;
    var segs = Math.max(count, live);
    var html =
      '<div class="prog-line"><span class="spinner"></span><span>' + esc(label) + " … " +
      segs + " Segment" + (segs === 1 ? "" : "e") + " fertig</span></div>" +
      '<div class="bar"><i></i></div>' +
      '<p class="hint">Stimme: ' + esc(A.voiceLabel(r.voice)) +
      (Number(r.attempts) > 1 ? " · Versuch " + Number(r.attempts) : "") +
      ". Diese Seite aktualisiert sich automatisch.</p>";
    if (segs > 0) {
      html += '<p class="hint ok-hint">▶ Der Player ist unten schon eingeblendet – du kannst jetzt anfangen zu hören.</p>';
    }
    setPanelHTML(html);
  }

  function renderPanelReady(info, token, r) {
    var segs = (state.player && state.player.renderId === r.id)
      ? state.player.segments.length : (Number(r.segment_count) || 0);
    var dur = Number(r.duration_sec) || (state.player ? state.player.totalDuration() : 0);
    if (!state.player || !state.player.segments.length) {
      setPanelHTML('<p class="hint">Hörbuch ist fertig, aber es wurden keine Segmente gefunden.</p>');
      return;
    }
    setPanelHTML(
      '<div class="ab-sum"><span class="badge ok">Fertig</span>' +
      '<span class="muted">' + segs + " Segmente · " + fmt(dur) + " · " + esc(A.voiceLabel(r.voice)) + "</span></div>" +
      '<div class="ab-actions">' +
      '<button type="button" class="primary big" id="abPlay">▶ Abspielen</button>' +
      '<button type="button" id="abRestart">↺ Von vorn</button>' +
      "</div>"
    );
    var bPlay = $("abPlay");
    var bRestart = $("abRestart");
    if (bPlay) bPlay.onclick = function () {
      var p = ensurePlayer();
      p.slideToPlayer();
      p.play();
    };
    if (bRestart) bRestart.onclick = function () {
      var p = ensurePlayer();
      p.clearPosition();
      p.hideNotice();
      p.loadSegment(0, true);
    };
  }

  async function renderPanelFailed(info, token, r) {
    var voice = r.voice || state.voice || A.voiceKey();
    var errText = r.error || "Unbekannter Fehler";
    var html = '<p class="err"><b>Fehlgeschlagen:</b> ' + esc(errText) + "</p>" +
      '<p class="hint">Stimme: ' + esc(A.voiceLabel(voice)) +
      (Number(r.attempts) ? " · Versuche: " + Number(r.attempts) : "") + "</p>" +
      '<div class="ab-actions">' +
      '<button type="button" class="primary" id="abRetry">↻ Erneut versuchen</button>' +
      '<button type="button" id="abRemove">🗑 Entfernen</button>' +
      "</div>";
    setPanelHTML(html);
    var bRetry = $("abRetry");
    var bRemove = $("abRemove");
    if (bRetry) bRetry.onclick = function () { retryFailedRender(info, token, r, voice, bRetry); };
    if (bRemove) bRemove.onclick = function () { removeFailedRender(info, token, r, bRemove); };
  }

  // Löscht den failed-Render (PocketBase: deleteRule 'status = "failed"') und
  // legt danach einen frischen Render (revision 0) für die aktive Stimme an.
  async function retryFailedRender(info, token, r, voice, btn) {
    if (btn) { btn.disabled = true; btn.textContent = "… wird neu angelegt"; }
    try {
      await A.pbDelete("wiki_renders", r.id);
    } catch (e) {
      if (token !== state.token) return;
      A.showError("Fehlgeschlagenen Render entfernen: " + e.message);
      setPanelHTML('<p class="err"><b>Fehlgeschlagen:</b> ' + esc(r.error || "Unbekannter Fehler") + "</p>" +
        '<p class="err">Löschen in PocketBase fehlgeschlagen: ' + esc(e.message) + "</p>" +
        '<div class="ab-actions"><button type="button" class="primary" id="abRetry">↻ Erneut versuchen</button>' +
        '<button type="button" id="abRemove">🗑 Entfernen</button></div>');
      var b2 = $("abRetry");
      var b3 = $("abRemove");
      if (b2) b2.onclick = function () { retryFailedRender(info, token, r, voice, b2); };
      if (b3) b3.onclick = function () { removeFailedRender(info, token, r, b3); };
      return;
    }
    if (token !== state.token) return;
    state.render = null;
    await prepareCurrent(info, token, voice, btn);
  }

  // Nur löschen: danach zeigt das Panel wieder „Als Hörbuch vorbereiten“.
  async function removeFailedRender(info, token, r, btn) {
    if (btn) { btn.disabled = true; btn.textContent = "… wird entfernt"; }
    try {
      await A.pbDelete("wiki_renders", r.id);
    } catch (e) {
      if (token !== state.token) return;
      A.showError("Render entfernen fehlgeschlagen: " + e.message);
      setPanelHTML('<p class="err"><b>Fehlgeschlagen:</b> ' + esc(r.error || "Unbekannter Fehler") + "</p>" +
        '<p class="err">Löschen in PocketBase fehlgeschlagen: ' + esc(e.message) + "</p>" +
        '<div class="ab-actions"><button type="button" class="primary" id="abRetry">↻ Erneut versuchen</button>' +
        '<button type="button" id="abRemove">🗑 Entfernen</button></div>');
      var b2 = $("abRetry");
      var b3 = $("abRemove");
      if (b2) b2.onclick = function () { retryFailedRender(info, token, r, state.voice || A.voiceKey(), b2); };
      if (b3) b3.onclick = function () { removeFailedRender(info, token, r, b3); };
      return;
    }
    if (token !== state.token) return;
    state.render = null;
    state.segments = [];
    await loadRenderFlow(info, token);
  }

  async function prepareCurrent(info, token, voice, btn) {
    // Maßgeblich ist immer die aktive Artikel-Stimme (state.voice), nicht die
    // Präferenz aus localStorage.
    voice = voice || state.voice || A.voiceKey();
    if (btn) { btn.disabled = true; btn.textContent = "… wird angelegt"; }
    try {
      var artRec = await A.upsertArticle({
        lang: info.lang, pageId: info.pageId, title: info.title, url: info.url,
      });
      if (token !== state.token) return;
      state.articleRec = artRec;
      var render;
      try {
        render = await A.createRender(artRec.id, voice);
      } catch (e) {
        if (e.status === 400) {
          var existing = await A.findRender(artRec.id, voice);
          if (existing) {
            render = existing;
            A.showInfo("Hörbuch existiert bereits – wird geladen.");
          } else throw e;
        } else throw e;
      }
      if (token !== state.token) return;
      state.render = render;
      await applyRender(info, token);
    } catch (e) {
      if (token !== state.token) return;
      A.showError("Vorbereiten fehlgeschlagen: " + e.message);
      setPanelHTML('<p class="err">Vorbereiten fehlgeschlagen: ' + esc(e.message) + "</p>" +
        '<div class="ab-actions"><button type="button" class="primary" id="abPrepare">▶ Erneut versuchen</button></div>');
      var b = $("abPrepare");
      if (b) b.onclick = function () { prepareCurrent(info, token, voice, b); };
    }
  }

  function onArticleVoiceChange() {
    var v = els.abVoice.value;
    // Explizite Wahl im Panel: gilt für diesen Artikel (state.voice) und
    // sperrt die Auto-Erkennung. Die Nutzer-Präferenz für neue Anfragen
    // (localStorage / Home-Select) bleibt unverändert.
    state.voice = v;
    state.voiceChosen = true;
    updateAbVoiceHint();
    if (!state.info) return;
    stopPolling();
    stopPlayer();
    state.render = null;
    state.segments = [];
    var token = ++state.token;
    setPanelHTML('<p class="muted">Lade …</p>');
    setBadge("…", "");
    loadRenderFlow(state.info, token);
  }

  /* ================================================================== */
  /* Player-Anbindung                                                    */
  /* ================================================================== */
  function ensurePlayer() {
    if (state.player) return state.player;
    var p = new window.WikiPlayer({
      audio: $("plAudio"),
      ui: {
        title: $("plTitle"),
        chapter: $("plChapter"),
        cur: $("plCur"),
        dur: $("plDur"),
        seek: $("plSeek"),
        total: $("plTotal"),
        play: $("plPlay"),
        prev: $("plPrev"),
        next: $("plNext"),
        back: $("plBack"),
        fwd: $("plFwd"),
        chaptersBtn: $("plChaptersBtn"),
        chapters: $("plChapters"),
        speed: $("plSpeed"),
        speedMenu: $("plSpeedMenu"),
        speedInput: $("plSpeedInput"),
        speedMinus: $("plSpeedMinus"),
        speedPlus: $("plSpeedPlus"),
        speedChips: $("plSpeedChips"),
        speedOk: $("plSpeedOk"),
        speedHint: $("plSpeedHint"),
        sleep: $("plSleep"),
        sleepMenu: $("plSleepMenu"),
        sleepInput: $("plSleepInput"),
        sleepChips: $("plSleepChips"),
        sleepStart: $("plSleepStart"),
        sleepOff: $("plSleepOff"),
        sleepStatus: $("plSleepStatus"),
        sleepHint: $("plSleepHint"),
        notice: $("plNotice"),
        noticeText: $("plNoticeText"),
        restart: $("plRestart"),
      },
      onError: function (msg) { A.showError(msg); },
      onResynth: requestResynth,
    });
    /* Player-Instanz global zugänglich machen (z. B. für Timer-API in
     * Tests/Konsole: WikiPlayer.startSleepTimer(...)). Der Konstruktor
     * liegt unter window.WikiPlayerClass. */
    window.WikiPlayerClass = window.WikiPlayerClass || window.WikiPlayer;
    window.WikiPlayer = p;
    p.slideToPlayer = function () {
      if (els.player && els.player.scrollIntoView) {
        try { els.player.scrollIntoView({ block: "nearest" }); } catch (e) { /* egal */ }
      }
    };
    state.player = p;
    return p;
  }

  function stopPlayer() {
    var p = state.player;
    if (p) {
      try { p.savePosition(true); } catch (e) { /* egal */ }
      p.pause();
      p.reset();
    }
    els.player.hidden = true;
    document.body.classList.remove("has-player");
  }

  /* ================================================================== */
  /* Init                                                                */
  /* ================================================================== */
  function init() {
    // Einmalige Migration: ein früherer Bug der Auto-Umschaltung hat
    // „schnell" in die Nutzer-Präferenz geschrieben.  Ohne Flag setzen wir
    // die Präferenz einmalig auf Qualität zurück; danach zählt jede bewusste
    // Wahl im Home-Select wieder normal.
    try {
      if (!localStorage.getItem("wiki_voice_migrated_v1")) {
        if (localStorage.getItem("wiki_audio_voice") !== "qualitaet") {
          localStorage.setItem("wiki_audio_voice", "qualitaet");
        }
        localStorage.setItem("wiki_voice_migrated_v1", "1");
      }
    } catch (e) { /* egal (Private Mode / Storage gesperrt) */ }

    var v = A.voiceKey();
    if (!Array.prototype.some.call(els.voice.options, function (o) { return o.value === v; })) v = "qualitaet";
    els.voice.value = v;
    els.abVoice.value = v;
    els.cfgInfo.textContent = "PocketBase: " + A.cfg().pbUrl;

    els.form.addEventListener("submit", onHomeSubmit);
    els.refreshList.addEventListener("click", function () { loadRenderList(false); });
    els.renderList.addEventListener("click", function (ev) {
      var btn = ev.target && ev.target.closest ? ev.target.closest(".ri-del") : null;
      if (!btn) return;
      ev.preventDefault();
      ev.stopPropagation();
      deleteRenderFromList(btn);
    });
    els.abToggle.addEventListener("click", togglePanel);
    els.abVoice.addEventListener("change", onArticleVoiceChange);
    els.voice.addEventListener("change", function () {
      // Präferenz für neue Anfragen – die Artikel-Stimme bleibt davon
      // unberührt (sie wird pro Artikel in state.voice gehalten).
      A.setVoiceKey(els.voice.value);
      updateHomeHint();
      updateAbVoiceHint();
    });
    var statusLine = $("statusLine");
    if (statusLine) statusLine.addEventListener("click", A.hideStatus);

    updateHomeHint();
    updateAbVoiceHint();
    window.addEventListener("hashchange", route);
    route();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
