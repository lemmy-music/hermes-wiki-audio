# wiki-audio worker

Holt Wikipedia-Artikel, zerlegt sie in Abschnitte, normalisiert den Text für
TTS, synthetisiert die Segmente über LocalAI und legt sie als `wiki_segments`
in PocketBase ab.

## Module

| Modul | Zweck |
| --- | --- |
| `wiki_audio/config.py` | `.env` aus dem Repo-Root (eigener Parser, Env-Variablen haben Vorrang), Presets `qualitaet`/`schnell` |
| `wiki_audio/pb.py` | PocketBase-Client (Admin-Login mit Token-Cache, list/get/create/update, Multipart-Upload) |
| `wiki_audio/wiki.py` | Ziel-URL parsen, Seite auflösen (`action=query`), HTML holen (`action=parse`), `extract_sections()` |
| `wiki_audio/clean.py` | `normalize()` für TTS: Fußnoten, IPA, Abkürzungen, Einheiten, **alle** Zahlen ausgeschrieben (Jahre 1100–2099 im Jahres-Stil, Dezimalkomma, Tausenderpunkte, Ordinalzahlen), Gedankenstriche |
| `wiki_audio/chunking.py` | Sätze bündeln zu Chunks ≤ 700 Zeichen, nie mitten im Satz; datums-/abkürzungssicher (`am 5. Januar 1946`, `3.5`, `z. B.`) |
| `wiki_audio/tts.py` | `synthesize()` gegen LocalAI (`/v1/audio/speech`), `probe_duration()` via ffprobe, `is_suspicious()`/`synthesize_guarded()` (Derail-Guard) |
| `wiki_audio/worker.py` | Poll-Loop: Jobs leasen, Rendern, Resume-fähig, Fehler → `queued`/`failed`; zusätzlich `wiki_rerenders` (Kapitel in-place neu synthetisieren) |
| `wiki_audio/cli.py` | `sections`, `render`, `enqueue`, `repair`, `resynth` |

## Setup

```bash
cd worker
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

Konfiguration kommt aus `/root/wiki-audio/.env` (siehe `.env.example` im
Repo-Root): `PB_URL`, `PB_ADMIN_EMAIL`, `PB_ADMIN_PASSWORD`, `LOCALAI_URL`,
`LOCALAI_API_KEY`, `POLL_INTERVAL`, `MAX_CHARS`, `DEFAULT_VOICE`. Echte
Umgebungsvariablen überschreiben die Datei. Optionale Zusatz-Knöpfe:
`CHUNK_CHARS` (700), `TTS_TIMEOUT` (900), `LEASE_MINUTES` (10),
`RETRY_DELAY` (60 s Backoff vor einem erneuten Versuch), `PROGRESS_EVERY` (5),
`MAX_ATTEMPTS` (3).

## Benutzung

```bash
# Abschnitte anzeigen (nur Wikipedia, kein PB)
.venv/bin/python -m wiki_audio.cli sections "https://de.wikipedia.org/wiki/Kaffee"

# Render-Job in PocketBase anlegen (idempotent, gibt render_id aus)
.venv/bin/python -m wiki_audio.cli enqueue "https://de.wikipedia.org/wiki/Kaffee" --preset schnell

# Worker: Endlosschleife (pollt alle POLL_INTERVAL Sekunden)
.venv/bin/python -m wiki_audio.worker

# Worker: Queue einmal leeren und beenden (Tests / E2E)
.venv/bin/python -m wiki_audio.worker --once

# Lokaler TTS-Spike ohne PocketBase -> /tmp/spike/000.mp3 ... + report.json
.venv/bin/python -m wiki_audio.cli render "https://de.wikipedia.org/wiki/Kaffee" \
    --preset qualitaet --out /tmp/spike --section 0 --max-segments 1

# Verdächtige Segmente eines Renders in-place neu synthetisieren
.venv/bin/python -m wiki_audio.cli repair or55mq3zsl5ujh9 [--dry-run]

# Ein einzelnes Kapitel (alle Segmente mit section_idx) in-place neu erzeugen
.venv/bin/python -m wiki_audio.cli resynth jyytj1hq0jydl1i --section 3 [--dry-run]
```

LocalAI ist CPU-only und darf **nicht** parallel angefragt werden – der Worker
synthetisiert streng sequentiell (Timeout 900 s pro Request). Ein `--preset
qualitaet`-Render des ganzen Kaffee-Artikels dauert ~1–2 Stunden; für kurze
Tests `--preset schnell` (piper) verwenden.

Resume: Existiert ein Segment `(render, idx)` bereits mit gleichem `text_hash`
und Audio-Datei, wird es übersprungen. Nach Fehlern wird der Render bis
`MAX_ATTEMPTS` (3) wieder auf `queued` gesetzt (mit `lease_until = jetzt +
RETRY_DELAY`, damit ein kaputter Backend nicht alle Versuche in Sekunden
verbrennt), danach auf `failed`. Unbekannte Stimmen (`voice` nicht in `PRESETS`)
gehen sofort auf `failed` mit `error="unknown voice: ..."`.

TTS-Derails: Das Qualitätsmodell entgleist sporadisch (~2 % der Requests) und
läuft in ein hartes Limit von 163,896 s Audio pro ~650-Zeichen-Chunk
(`duration/chars` ≈ 0,25 statt normal ≈ 0,062). Nach jeder Synthese prüft
`tts.is_suspicious()` (Ratio > 0,11 bei `chars >= 80` oder `duration > 120 s`);
verdächtige Segmente werden bis zu 2× mit demselben Text wiederholt, danach mit
`suspect=true` (+ `synth_attempts`) gespeichert und als ERROR geloggt. Der
Resume-Pfad überspringt `suspect`-Segmente nicht, sondern synthetisiert sie neu.
`cli repair <render_id>` findet solche Segmente (Flag oder Ratio), erzeugt sie
mit der Voice des Renders neu und aktualisiert Render-Summe/`segment_count`;
ein zweiter Lauf meldet „nichts zu tun“.

Kapitel-Resynth: Die App legt pro Kapitel eine Zeile in `wiki_rerenders`
(`render`, `section_idx`, `status=queued`) an; die App darf nur lesen/anlegen
(`updateRule`/`deleteRule` = Admin). Der Worker nimmt queued Zeilen im selben
Poll-Loop wie die Renders (`queued` → `running` → `done`/`failed` + `error`),
synthetisiert die vorhandenen Segmente des Kapitels mit der Voice des Renders
neu (Text, `idx`, `section_idx`, `heading`, `text_hash` bleiben unverändert,
nur Audiodatei + Metriken werden ersetzt) und setzt danach
`wiki_renders.duration_sec` auf die Summe aller Segmente. Bei einem TTS-Fehler
bleibt der Rest des Kapitels unangetastet, die Anfrage geht auf `failed`.
`section_idx` ist wie `idx` nicht `required` (section 0 = Einleitung).

Schema-Hinweis: PocketBase behandelt die Zahl `0` als „leer“, deshalb dürfen
`wiki_segments.idx`/`section_idx` **nicht** `required` sein – sonst lässt sich
das erste Segment (`idx=0`) nie speichern. `tools/pb_schema.py` setzt das
(inklusive `created`/`updated`-Autodate-Feldern für die Queue-Sortierung) und
aktualisiert bestehende Collections idempotent per PATCH.

## Tests

```bash
cd worker
.venv/bin/python -m pytest -q                     # Unit-Tests (offline, Fixture-basiert)
RUN_INTEGRATION=1 .venv/bin/python -m pytest tests/test_integration.py -v   # gegen laufende Dienste
```

`tests/fixtures/kaffee.html` ist ein gespeicherter `action=parse`-Dump des
Artikels „Kaffee“ (rev 272651883), damit die Wiki-Tests offline laufen.
