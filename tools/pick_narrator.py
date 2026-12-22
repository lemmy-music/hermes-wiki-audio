#!/usr/bin/env python3
"""Sucht per VoiceDesign eine tiefe maennliche Stimme (F0 < 115 Hz) und legt daraus
ein Voice-Library-Profil an (Klon-Referenz), damit die Stimme deterministisch bleibt."""
import json, subprocess, sys, time, requests

BASE = "http://192.168.2.10:8081"
KEY = open("/root/.hermes/secrets/localai_api_key").read().strip()
H = {"Authorization": "Bearer " + KEY}
sys.path.insert(0, "/root/wiki-audio/tools")
from f0 import median_f0

# Kein Ziffern -> Transkript ist exakt bekannt (Basis fuer sauberes Klonen)
REF_TEXT = ("Kaffee ist ein Getränk aus gerösteten Kaffeebohnen. Der Anbau erfolgt in den Tropen, "
            "hauptsächlich in Südamerika, Afrika und Asien. Die Pflanzen benötigen ein warmes, "
            "feuchtes Klima und gedeihen am besten in Höhenlagen zwischen sechshundert und "
            "zweitausend Metern.")
INSTR = "männlich, tief, warm, ruhig, langsam, eindringlicher Erzähler"
VD = "qwen3-tts-cpp-1.7b-voicedesign-q4"

def design(out):
    r = requests.post(BASE + "/v1/audio/speech", headers=H, timeout=900, json={
        "model": VD, "input": REF_TEXT, "response_format": "mp3",
        "instructions": INSTR, "language": "de"})
    r.raise_for_status()
    open(out, "wb").write(r.content)

best = None
for attempt in range(1, 7):
    out = f"/tmp/cand_{attempt}.mp3"
    t0 = time.time(); design(out)
    f0 = median_f0(out) or 0
    print(f"Versuch {attempt}: F0={f0:.0f} Hz ({time.time()-t0:.0f}s)", flush=True)
    if best is None or f0 < best[0]:
        best = (f0, out)
    if f0 and f0 < 115:
        break
print("Kandidat:", best)

if not best or best[0] >= 140:
    print("Kein männlicher Kandidat gefunden")
    sys.exit(1)

# WAV konvertieren (24 kHz mono 16 bit) und Profil anlegen
wav = "/tmp/narrator_ref.wav"
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", best[1], "-ar", "24000", "-ac", "1",
                "-c:a", "pcm_s16le", wav], check=True)
with open(wav, "rb") as fh:
    r = requests.post(BASE + "/api/voice-profiles", headers=H, timeout=300, files=[
        ("name", (None, "Erzaehler tief maennlich de")),
        ("language", (None, "de")),
        ("transcript", (None, REF_TEXT)),
        ("consent_confirmed", (None, "true")),
        ("audio", ("narrator_ref.wav", fh, "audio/wav")),
    ])
print("Profil-Status:", r.status_code, r.text[:300])
if r.status_code not in (200, 201):
    sys.exit(1)
prof = r.json()
ref = prof.get("voice") or prof.get("reference") or prof.get("id")
print("PROFILE_REF:", ref)
json.dump({"ref": ref, "f0": best[0], "candidate": best[1], "profile": prof},
          open("/tmp/narrator_profile.json", "w"), indent=1)
