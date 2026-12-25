#!/usr/bin/env python3
"""PocketBase-Admin-Login + Collection-Liste (read-only)."""
import json, pathlib, urllib.request

PB = "http://192.168.2.10:8090"
email, password = pathlib.Path("/root/.hermes/secrets/pocketbase_admin").read_text().strip().splitlines()


def post(path, payload, token=None):
    h = {"Content-Type": "application/json"}
    if token:
        h["Authorization"] = token
    r = urllib.request.Request(PB + path, data=json.dumps(payload).encode(), headers=h)
    with urllib.request.urlopen(r, timeout=15) as resp:
        return json.loads(resp.read())


def get(path, token):
    r = urllib.request.Request(PB + path, headers={"Authorization": token})
    with urllib.request.urlopen(r, timeout=15) as resp:
        return json.loads(resp.read())


def patch(path, payload, token):
    h = {"Content-Type": "application/json", "Authorization": token}
    r = urllib.request.Request(PB + path, data=json.dumps(payload).encode(),
                              headers=h, method="PATCH")
    with urllib.request.urlopen(r, timeout=15) as resp:
        return json.loads(resp.read())


if __name__ == "__main__":
    auth = post("/api/collections/_superusers/auth-with-password", {"identity": email, "password": password})
    tok = auth["token"]
    print("login ok, token len", len(tok))
    cols = get("/api/collections?perPage=100", tok)
    for c in cols["items"]:
        print(f"{c['name']:20} type={c['type']:6} fields={len(c['fields'])} list={c['listRule']!r} create={c['createRule']!r}")
