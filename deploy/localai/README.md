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

- Der `-core`-Tag hat keine Python-Deps → Backends wie `coqui` fehlen. Immer den vollen Tag nehmen.
- Windows-PC: Docker Desktop braucht WSL2 + `nvidia-container-toolkit` in der WSL-Distro, sonst kein GPU-Zugriff.
- Ohne Watchdog bleibt das Modell im VRAM liegen (stört Gaming) → `LOCALAI_WATCHDOG_IDLE` ist gesetzt.
- Kein Auto-Update: Image-Tag ist auf `v5.3.0` gepinnt.
