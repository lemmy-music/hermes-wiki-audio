# wiki-audio · Web-Frontend

Statische Vanilla-HTML/JS-App (kein Build, keine Frameworks, keine npm-Abhängigkeiten):
Wikipedia-Artikel lesen **und** als Hörbuch anhören. Mobile-first, UI auf Deutsch.

## Dateien

| Datei | Zweck |
|---|---|
| `index.html` | App-Shell: Start-Ansicht, Artikel-Ansicht, Player-Leiste (eine Seite, Hash-Routing) |
| `style.css` | Dunkles, mobil-first UI (Farben wie `compare/index.html`) |
| `config.js` | **Einzige Stelle mit der PocketBase-URL** (`window.WIKI_AUDIO_CONFIG`) |
| `api.js` | PocketBase- und Wikipedia-Zugriff, Helfer, Statuszeile |
| `player.js` | Player: ein `<audio>`, Segmente, Kapitel, Position, Media Session |
| `app.js` | Routing, Startseite, Artikel-Ansicht, Render-Anfragen/Polling |

Klassische `<script>`-Tags in dieser Reihenfolge: `config.js` → `api.js` → `player.js` → `app.js`.
Kein Bundler, kein Server-Rewrite nötig (Hash-Routing: `#/`, `#/a/<lang>/<title>`).

## Routen

* `#/` – Startseite: Eingabe (Wikipedia-URL oder Titel), Sprache, Stimme, Hörbuchliste
* `#/a/<lang>/<title>` – Artikel: Lese-Ansicht + Hörbuch-Panel + Player

## Funktionsweise

1. **Artikeltext**: Wikipedia `action=query` (auflösen, Redirects, pageprops) → `action=parse` (HTML).
   Das HTML wird gesäubert (`<script>`, `<style>`, `on*`, `javascript:`), Links werden umgeschrieben:
   interne `/wiki/X` → `#/a/<lang>/X`, externe → `target=_blank rel=noopener`, Bilder auf `https://…wikimedia.org`.
2. **Hörbuch**: Suche in PocketBase nach `wiki_renders` (`article` + `voice`).
   Fehlt ein Render, legt die App `wiki_articles` (Upsert) und `wiki_renders` (`status="queued"`, `revision=0`) an.
   Der Worker (systemd, pollt alle 3 s) übernimmt den Job: `fetching` → `rendering` → `ready`.
   Die Seite pollt alle 3 s; sobald Segmente da sind, ist der Player schon nutzbar.
3. **Player**: ein `<audio preload="metadata">`, `src` = Segment-URL
   (`<pbUrl>/api/files/wiki_segments/<segment_id>/<datei>.mp3`). Bei `ended` wird das nächste Segment geladen.
   Kapitel = Gruppierung nach `section_idx` (Überschrift = `heading`), Position in `localStorage`
   (`wiki_audio_pos_<render_id>`) mit „Weiterhören“-Hinweis. Media Session API wird gesetzt, wenn vorhanden.
   Jede Kapitelzeile hat rechts einen dezenten ↻-Knopf (`title="Kapitel neu erzeugen"`): Bestätigung →
   POST `wiki_rerenders` (`render`, `section_idx`, `status="queued"`, der Klick löst keinen Kapitelsprung aus) →
   Polling alle 3 s (max. 5 min); bei `done` werden die Segmente neu geladen (neue Dateinamen) und das
   laufende Segment ab gleicher Position weitergespielt, bei `failed` erscheint `error` in der Statuszeile.

## Konfiguration

`config.js`:

```js
window.WIKI_AUDIO_CONFIG = {
  pbUrl: "http://192.168.2.10:8090",
  defaultVoice: "qualitaet",
};
```

* Für HTTPS später nur `pbUrl` austauschen (PocketBase dann ebenfalls über HTTPS bereitstellen – sonst blockt der Browser Mixed Content).
* Override ohne Deploy in der Browser-Konsole:
  `localStorage.setItem("wiki_audio_config", JSON.stringify({ pbUrl: "https://pb.example.org" }))`
* Gewählte Stimme: `localStorage["wiki_audio_voice"]` (`qualitaet` | `schnell`).
* CORS: PocketBase antwortet mit `Access-Control-Allow-Origin: *` (auch für Datei-Downloads und POST-Preflight),
  Wikipedia wird mit `&origin=*` abgefragt.

## Deployment

Dockge-Stack `wiki-app` auf LXC115 (`docker-swarm`), nginx:alpine, Port **8083**:

```bash
scp app/index.html app/style.css app/config.js app/api.js app/player.js app/app.js \
    docker-swarm:/opt/dockge/stacks/wiki-app/web/
scp deploy/wiki-app/compose.yaml deploy/wiki-app/nginx.conf docker-swarm:/opt/dockge/stacks/wiki-app/
ssh docker-swarm 'chmod 644 /opt/dockge/stacks/wiki-app/web/* && cd /opt/dockge/stacks/wiki-app && docker compose up -d'
```

→ <http://192.168.2.10:8083> (nur LAN). Dateien müssen für `nginx` lesbar sein (644), sonst 403.

## Bekannte Fallstricke

* **Stimme „qualitaet“** (qwen3 1.7b, CPU) braucht ~40–70 s pro Segment → ein langer Artikel dauert 1–3 h.
  „schnell“ (Piper) ~1,5 s/Segment. Das Frontend zeigt den Fortschritt und pollt weiter.
* **Update-Regel**: `wiki_renders`/`wiki_articles` dürfen im Frontend nur lesen und anlegen (Update nur Admin).
  Deshalb „Erneut versuchen“ = neuen Render mit `revision: 0` anlegen; das geht nur, wenn kein Render mit
  `revision=0` existiert (UNIQUE `article, revision, voice`). Sonst zeigt die App einen Hinweis.
* **Redirects**: Wikipedia-Titel werden kanonisiert; die Route wird per `history.replaceState` angepasst.
* **Begriffsklärungsseiten** werden erkannt (`pageprops.disambiguation`) und nicht als Hörbuch angeboten.
* **Wikipedia-Bilder** kommen inzwischen von `//thumb.wikimedia.org` (nicht `upload.`), deshalb werden alle
  protokoll-relativen Bild-URLs auf `https://` umgeschrieben.
