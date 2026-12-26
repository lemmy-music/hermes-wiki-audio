/*
 * api.js – Zugriff auf PocketBase und die Wikipedia-API.
 *
 * Klassisches Script (kein Modul, kein Build). Stellt window.WikiApi bereit.
 */
(function () {
  "use strict";

  var FALLBACK_CFG = { pbUrl: "http://192.168.2.10:8090", defaultVoice: "qualitaet" };
  var VOICES = { qualitaet: "Qualität (Erzähler)", schnell: "Schnell (Piper)" };

  /* ------------------------------------------------------------------ */
  /* Konfiguration / Einstellungen                                       */
  /* ------------------------------------------------------------------ */
  function cfg() {
    var base = Object.assign({}, FALLBACK_CFG, window.WIKI_AUDIO_CONFIG || {});
    try {
      var ov = JSON.parse(localStorage.getItem("wiki_audio_config") || "null");
      if (ov && typeof ov === "object") Object.assign(base, ov);
    } catch (e) { /* egal */ }
    base.pbUrl = String(base.pbUrl || "").replace(/\/+$/, "");
    return base;
  }

  function voiceKey() {
    try {
      var v = localStorage.getItem("wiki_audio_voice");
      if (v) return v;
    } catch (e) { /* egal */ }
    return cfg().defaultVoice || "qualitaet";
  }

  function setVoiceKey(v) {
    try { localStorage.setItem("wiki_audio_voice", v); } catch (e) { /* egal */ }
  }

  function voiceLabel(v) { return VOICES[v] || v || "?"; }

  /* ------------------------------------------------------------------ */
  /* Kleine Helfer                                                       */
  /* ------------------------------------------------------------------ */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function fmtTime(seconds) {
    var s = Number(seconds);
    if (!isFinite(s) || s < 0) s = 0;
    s = Math.floor(s);
    var m = Math.floor(s / 60);
    var r = s % 60;
    return m + ":" + (r < 10 ? "0" : "") + r;
  }

  function qs(params) {
    var out = [];
    Object.keys(params || {}).forEach(function (k) {
      var v = params[k];
      if (v === undefined || v === null || v === "") return;
      out.push(encodeURIComponent(k) + "=" + encodeURIComponent(String(v)));
    });
    return out.join("&");
  }

  /* ------------------------------------------------------------------ */
  /* Statuszeile (sichtbare Fehler)                                      */
  /* ------------------------------------------------------------------ */
  var statusTimer = null;

  function showStatus(msg, kind) {
    var el = document.getElementById("statusLine");
    if (!el) return;
    el.textContent = String(msg);
    el.className = "show" + (kind === "info" ? " info" : "");
    clearTimeout(statusTimer);
    statusTimer = setTimeout(hideStatus, kind === "info" ? 5000 : 12000);
  }

  function hideStatus() {
    var el = document.getElementById("statusLine");
    if (el) el.className = "";
  }

  function showError(msg) { showStatus(msg, "err"); }
  function showInfo(msg) { showStatus(msg, "info"); }

  /* ------------------------------------------------------------------ */
  /* PocketBase                                                          */
  /* ------------------------------------------------------------------ */
  async function pbRequest(path, opts) {
    opts = opts || {};
    var headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    var res;
    try {
      res = await fetch(cfg().pbUrl + path, Object.assign({}, opts, { headers: headers }));
    } catch (e) {
      throw new Error("PocketBase nicht erreichbar: " + (e && e.message ? e.message : e));
    }
    if (!res.ok) {
      var text = "";
      try { text = await res.text(); } catch (e) { /* egal */ }
      var msg = "HTTP " + res.status;
      try {
        var j = JSON.parse(text);
        var parts = [];
        if (j.message) parts.push(j.message);
        if (j.data && typeof j.data === "object") {
          Object.keys(j.data).forEach(function (k) {
            var d = j.data[k];
            if (d && d.message) parts.push(k + ": " + d.message);
          });
        }
        msg += " – " + (parts.length ? parts.join("; ") : text.slice(0, 200));
      } catch (e) {
        if (text) msg += " – " + text.slice(0, 200);
      }
      var err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    // DELETE liefert 204 ohne Body – res.json() würde hier werfen.
    if (res.status === 204) return null;
    return res.json();
  }

  function pbList(collection, params) {
    params = params || {};
    var q = qs({
      page: params.page || 1,
      perPage: params.perPage || 50,
      sort: params.sort || "",
      filter: params.filter || "",
      expand: params.expand || "",
      fields: params.fields || "",
    });
    return pbRequest("/api/collections/" + encodeURIComponent(collection) + "/records?" + q, {});
  }

  function pbCreate(collection, data) {
    return pbRequest("/api/collections/" + encodeURIComponent(collection) + "/records", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(data),
    });
  }

  function pbDelete(collection, id) {
    return pbRequest("/api/collections/" + encodeURIComponent(collection) + "/records/" +
      encodeURIComponent(String(id || "")), { method: "DELETE" });
  }

  function findArticle(lang, pageId) {
    return pbList("wiki_articles", {
      filter: 'lang="' + lang + '" && page_id=' + Number(pageId),
      perPage: 1,
    }).then(function (j) { return (j.items && j.items[0]) || null; });
  }

  async function upsertArticle(article) {
    var rec = await findArticle(article.lang, article.pageId);
    if (rec) return rec;
    try {
      return await pbCreate("wiki_articles", {
        lang: article.lang,
        page_id: Number(article.pageId),
        title: article.title,
        url: article.url,
      });
    } catch (e) {
      if (e.status === 400) {
        // UNIQUE(lang, page_id): wurde parallel angelegt -> nochmal lesen
        rec = await findArticle(article.lang, article.pageId);
        if (rec) return rec;
      }
      throw e;
    }
  }

  function findRender(articleId, voice) {
    return pbList("wiki_renders", {
      filter: 'article="' + articleId + '" && voice="' + voice + '"',
      sort: "-updated",
      perPage: 1,
    }).then(function (j) { return (j.items && j.items[0]) || null; });
  }

  function findRevZero(articleId, voice) {
    return pbList("wiki_renders", {
      filter: 'article="' + articleId + '" && voice="' + voice + '" && revision=0',
      perPage: 1,
    }).then(function (j) { return (j.items && j.items[0]) || null; });
  }

  function createRender(articleId, voice) {
    return pbCreate("wiki_renders", {
      article: articleId,
      revision: 0,
      voice: voice,
      status: "queued",
      attempts: 0,
      priority: 0,
    });
  }

  function renderById(id) {
    return pbRequest("/api/collections/wiki_renders/records/" + encodeURIComponent(id), {});
  }

  /* ---------------- Kapitel neu erzeugen (wiki_rerenders) ---------------- */
  function createRerender(renderId, sectionIdx) {
    return pbCreate("wiki_rerenders", {
      render: renderId,
      section_idx: Number(sectionIdx) || 0,
      status: "queued",
    });
  }

  function listPendingRerenders(renderId) {
    return pbList("wiki_rerenders", {
      filter: 'render="' + renderId + '" && (status="queued" || status="running")',
      sort: "created",
      perPage: 50,
    }).then(function (j) { return j.items || []; });
  }

  function findPendingRerender(renderId, sectionIdx) {
    return listPendingRerenders(renderId).then(function (items) {
      var n = Number(sectionIdx) || 0;
      for (var i = 0; i < items.length; i++) {
        if (Number(items[i].section_idx) === n) return items[i];
      }
      return null;
    });
  }

  function rerenderById(id) {
    return pbRequest("/api/collections/wiki_rerenders/records/" + encodeURIComponent(id), {});
  }

  function listSegments(renderId) {
    return pbList("wiki_segments", {
      filter: 'render="' + renderId + '"',
      sort: "idx",
      perPage: 500,
      fields: "id,idx,section_idx,heading,duration_sec,chars,audio",
    }).then(function (j) {
      var base = cfg().pbUrl;
      return (j.items || []).map(function (s) {
        var file = s.audio
          ? base + "/api/files/wiki_segments/" + encodeURIComponent(s.id) + "/" + encodeURIComponent(s.audio)
          : "";
        return {
          id: s.id,
          idx: Number(s.idx) || 0,
          section_idx: Number(s.section_idx) || 0,
          heading: s.heading || "Abschnitt",
          duration: Number(s.duration_sec) || 0,
          chars: Number(s.chars) || 0,
          url: file,
        };
      }).filter(function (s) { return !!s.url; })
        .sort(function (a, b) { return a.idx - b.idx; });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Wikipedia (CORS: origin=* ist Pflicht)                              */
  /* ------------------------------------------------------------------ */
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  async function wikiApi(lang, params) {
    var q = qs(Object.assign({ format: "json", formatversion: 2, origin: "*" }, params));
    var url = "https://" + encodeURIComponent(lang) + ".wikipedia.org/w/api.php?" + q;
    for (var attempt = 0; attempt < 2; attempt++) {
      var r;
      try {
        r = await fetch(url, { headers: { Accept: "application/json" } });
      } catch (e) {
        throw new Error("Wikipedia nicht erreichbar: " + (e && e.message ? e.message : e));
      }
      if (r.status === 429 || r.status === 503) {
        // Wikimedia drosselt anonyme Anfragen: einmal warten und erneut versuchen.
        if (attempt === 0) { await sleep(2500); continue; }
        throw new Error("Wikipedia drosselt gerade die Anfragen (HTTP " + r.status + ") – bitte einen Moment warten und erneut versuchen.");
      }
      if (!r.ok) throw new Error("Wikipedia-API: HTTP " + r.status);
      return r.json();
    }
    throw new Error("Wikipedia-API: keine Antwort");
  }

  function sanitizeLang(lang) {
    var l = String(lang || "").toLowerCase();
    return /^[a-z]{2,3}(-[a-z]+)?$/.test(l) ? l : "de";
  }

  // responses im Speicher cachen: spart Wikipedia-Aufrufe beim Hin- und Her-Navigieren
  var resolveCache = {};
  var contentCache = {};        // "lang:pageid" -> html
  var contentOrder = [];
  var CONTENT_CACHE_MAX = 4;

  async function wikiResolve(lang, title) {
    var l = sanitizeLang(lang);
    var cacheKey = l + ":" + String(title || "").trim().toLowerCase();
    if (resolveCache[cacheKey]) return resolveCache[cacheKey];
    var data = await wikiApi(l, {
      action: "query",
      redirects: 1,
      prop: "info|pageprops",
      inprop: "url",
      titles: title,
    });
    var pages = (data.query && data.query.pages) || [];
    var page = pages[0];
    if (!page || page.missing || page.pageid === undefined || page.invalid) {
      throw new Error("Artikel nicht gefunden: „" + title + "“ (" + l + ")");
    }
    var info = {
      lang: l,
      pageId: page.pageid,
      title: page.title,
      revid: page.lastrevid || 0,
      url: page.fullurl || ("https://" + l + ".wikipedia.org/wiki/" + encodeURIComponent(String(title).replace(/ /g, "_"))),
      disambiguation: !!(page.pageprops && page.pageprops.disambiguation !== undefined),
    };
    resolveCache[cacheKey] = info;
    resolveCache[l + ":" + String(info.title).trim().toLowerCase()] = info;
    return info;
  }

  async function wikiContent(lang, pageId) {
    var l = sanitizeLang(lang);
    var cacheKey = l + ":" + String(pageId);
    if (contentCache[cacheKey]) return contentCache[cacheKey];
    var data = await wikiApi(l, {
      action: "parse",
      pageid: pageId,
      prop: "text",
      disablelimitreport: 1,
    });
    if (data.error) throw new Error("Wikipedia: " + (data.error.info || data.error.code || "Fehler"));
    var html = data.parse && data.parse.text;
    if (!html) throw new Error("Wikipedia: leerer Artikelinhalt");
    contentCache[cacheKey] = html;
    contentOrder.push(cacheKey);
    while (contentOrder.length > CONTENT_CACHE_MAX) {
      var old = contentOrder.shift();
      delete contentCache[old];
    }
    return html;
  }

  window.WikiApi = {
    cfg: cfg,
    voiceKey: voiceKey,
    setVoiceKey: setVoiceKey,
    voiceLabel: voiceLabel,
    esc: esc,
    fmtTime: fmtTime,
    qs: qs,
    showStatus: showStatus,
    showError: showError,
    showInfo: showInfo,
    hideStatus: hideStatus,
    pbRequest: pbRequest,
    pbList: pbList,
    pbCreate: pbCreate,
    pbDelete: pbDelete,
    findArticle: findArticle,
    upsertArticle: upsertArticle,
    findRender: findRender,
    findRevZero: findRevZero,
    createRender: createRender,
    renderById: renderById,
    createRerender: createRerender,
    listPendingRerenders: listPendingRerenders,
    findPendingRerender: findPendingRerender,
    rerenderById: rerenderById,
    listSegments: listSegments,
    wikiResolve: wikiResolve,
    wikiContent: wikiContent,
    sanitizeLang: sanitizeLang,
  };
})();
