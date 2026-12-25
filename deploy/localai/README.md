# LocalAI — TTS-Testhost (GPU-PC 192.168.2.32)

Eine Engine für alle TTS-Kandidaten, OpenAI-kompatible API, WebUI mit TTS-Tab.

## Start

```bash
cp .env.example .env   # LOCALAI_API_KEY setzen
docker compose up -d
# UI + API: http://192.168.2.32:8080
```

Modell aus der Galerie installieren (im UI oder per CLI):

```bash
docker exec -it localai local-ai models install <name>
# z. B. qwen3-tts, chatterbox, omnivoice, kokoro, piper, voxcpm
```

## API (OpenAI-kompatibel)

```bash
curl http://192.168.2.32:8080/v1/audio/speech \
  -H "Authorization: Bearer <LOCALAI_API_KEY>" -H "Content-Type: application/json" \
  -d '{"model":"<tts-model>","input":"Hallo Welt","voice":"<voice>","response_format":"mp3"}' \
  -o out.mp3
```

Modelle listen: `GET /v1/models`, Stimmen: `GET /v1/audio/voices?model=<model>`.

## Fallstricke

- **RAM-Schutz (gesetzt):** `LOCALAI_MAX_ACTIVE_BACKENDS=1` (nur ein Modell gleichzeitig, LRU-Eviction beim Modellwechsel) + `LOCALAI_WATCHDOG_IDLE_TIMEOUT=15s` (Modell nach 15 s Idle raus). Gemessen: idle ~1,2 GB, mit 1.7B-Modell ~3,2 GB. Kosten: jeder Modellwechsel ~5–8 s Ladezeit.
- **Pitfall:** Ohne die beiden Settings sammelt LocalAI jedes benutzte Modell im RAM an — mit 5 installierten Modellen war der LXC bei 12,5/12,5 GB und hing komplett (SSH/HTTP Timeouts), nur Reboot half.
- **Persistenz:** `./data:/data` als Volume (enthält `voice-profiles/`). Nur den Unterpfad `data/voice-profiles` zu mounten geht **nicht** — dann antwortet `/api/voice-profiles` mit 500 `permission denied`, weil die App das Verzeichnis selbst anlegen/umbenennen will. Nach `docker cp` aus dem Container: `chown -R 10001:10001 data`.
- **Profil aus einem VoiceDesign-Treffer bauen:** Clip in der Studio-Seite unten hochladen, Transkript = exakt das Gesprochene (Ziffern ausgeschrieben: „neunzehnhundertneunundneunzig"), Häkchen, anlegen. Danach mit `qwen3-tts-cpp-1.7b-base-q4` + `voice=localai://voice-profiles/<id>` für *beliebige* Texte nutzbar (auch 0.6b-base). CustomVoice/VoiceDesign nehmen keine Profile.
- **Nach jedem `models install`:** `chown -R 10001:10001 models backends` und `docker compose restart`. LocalAI gibt /backends an uid 10001 ab, die installierten Dateien gehören aber root → sonst `Backend not found` (500) beim ersten Request. Der Restart ist zusätzlich nötig, damit das neue Modell in `/v1/models` auftaucht.
- Das CLI im Container liegt unter **`/local-ai`**, nicht im PATH (`docker exec localai /local-ai models list`).
- Der `-core`-Tag hat keine Python-Deps → Backends wie `coqui` fehlen. Immer den vollen Tag nehmen.
- Windows-PC: Docker Desktop braucht WSL2 + `nvidia-container-toolkit` in der WSL-Distro, sonst kein GPU-Zugriff. (AMD-Karte: kein Passthrough in WSL2, dann nur Vulkan-Binary nativ.)
- Ohne Watchdog bleibt das Modell im VRAM/RAM liegen → `LOCALAI_WATCHDOG_IDLE` ist gesetzt.
- Kein Auto-Update: Image-Tag ist auf `v5.3.0` gepinnt.
- RAM: 4 GB (alter Host) reichte für `qwen3-tts-cpp-0.6b` nicht — OOM genau am Ende der Synthese. Aktuell 10 GB.


## TTS-Studio (LAN)

`http://192.168.2.10:8082` — `compare/index.html` als nginx-Container (`tts-studio`) im selben Stack.
- Text, Zeilen aus Modell + `voice`/`instructions`/Sprache, je Zeile ▶, Player + RTF + Download
- Voice-Profile: Referenzclip hochladen oder aufnehmen (+ exaktes Transkript) → `localai://voice-profiles/<id>`
- LAN-Kopie liest den API-Key automatisch aus `web/key.txt` (nicht im Repo). Auf GitHub Pages (https) fehlt die Datei und Mixed-Content blockt http → dort nur mit HTTPS-Endpoint nutzbar.

## Messwerte (LXC115 auf minisforum6900hx, 8 Threads, CPU-only)

| Modell | RTF (Synthese/Audio) | 20-Min-Artikel |
|---|---|---|
| vits-piper de_DE-thorsten | 0,13 (8× schneller) | ~2,5 min |
| qwen3-tts-cpp-0.6b-base-q4 | ~0,98 (≈ Echtzeit) | ~20 min |
| qwen3-tts-cpp-1.7b-base-q4 | ~1,21 | ~24 min |
