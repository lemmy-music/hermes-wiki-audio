#!/usr/bin/env python3
"""Kleiner LocalAI-Client: Modelle listen, Test-Synthese, RTF messen."""
import argparse, json, pathlib, sys, time
import urllib.request

BASE = "http://192.168.2.10:8081"
KEY = pathlib.Path("/root/.hermes/secrets/localai_api_key").read_text().strip()


def req(path, payload=None, raw=False, timeout=900):
    data = json.dumps(payload).encode() if payload is not None else None
    r = urllib.request.Request(BASE + path, data=data,
                               headers={"Authorization": f"Bearer {KEY}",
                                        "Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        b = resp.read()
    return b if raw else json.loads(b)


def models():
    return [m["id"] for m in req("/v1/models")["data"]]


def speak(model, text, voice=None, out=None, instructions=None):
    payload = {"model": model, "input": text, "response_format": "mp3"}
    if voice:
        payload["voice"] = voice
    if instructions:
        payload["instructions"] = instructions
    t0 = time.time()
    audio = req("/v1/audio/speech", payload, raw=True)
    dt = time.time() - t0
    p = pathlib.Path(out or f"/tmp/tts_{model.replace('@', '_')}.mp3")
    p.write_bytes(audio)
    return p, dt, len(audio)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "speak"])
    ap.add_argument("--model")
    ap.add_argument("--voice")
    ap.add_argument("--text")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.cmd == "list":
        print("\n".join(models()))
    else:
        p, dt, size = speak(a.model, a.text, a.voice, a.out)
        print(json.dumps({"model": a.model, "file": str(p), "bytes": size, "sec": round(dt, 2)}))
