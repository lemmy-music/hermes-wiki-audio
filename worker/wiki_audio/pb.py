"""Thin PocketBase REST client (httpx).

Only the handful of operations the worker needs: auth, list/get/create/update
and multipart upload.  The superuser token is cached and refreshed on 401 or
when it is older than 45 minutes.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from . import config


class PBError(Exception):
    """Raised when PocketBase answers with an unexpected status."""

    def __init__(self, status: int, message: str):
        super().__init__(f"PocketBase {status}: {message}")
        self.status = status
        self.message = message


def quote_filter_value(value: str) -> str:
    """Escape a string for use inside a double-quoted PocketBase filter."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


class PBClient:
    def __init__(
        self,
        base_url: str | None = None,
        email: str | None = None,
        password: str | None = None,
        timeout: float = 60.0,
    ):
        self.base_url = (base_url or config.PB_URL).rstrip("/")
        self.email = email if email is not None else config.PB_ADMIN_EMAIL
        self.password = password if password is not None else config.PB_ADMIN_PASSWORD
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)
        self._token: str | None = None
        self._token_time: float = 0.0

    # --- auth ---------------------------------------------------------------
    def token(self, force: bool = False) -> str:
        # Tokens live ~1h; refresh generously early.
        cached = self._token
        if not force and cached is not None and (time.time() - self._token_time) < 45 * 60:
            return cached
        resp = self._client.post(
            "/api/collections/_superusers/auth-with-password",
            json={"identity": self.email, "password": self.password},
        )
        if resp.status_code != 200:
            raise PBError(resp.status_code, f"admin login failed: {resp.text[:300]}")
        data = resp.json()
        token: str = data["token"]
        self._token = token
        self._token_time = time.time()
        return token

    def _headers(self, force_auth: bool = False) -> dict[str, str]:
        # NOTE: PocketBase expects the raw token, *not* a "Bearer " prefix.
        return {"Authorization": self.token(force=force_auth)}

    # --- low level ----------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        retry_auth: bool = True,
    ) -> httpx.Response:
        resp = self._client.request(
            method, path, params=params, json=json, files=files, data=data,
            headers=self._headers(),
        )
        if resp.status_code == 401 and retry_auth:
            # Token expired (or was never valid): re-login once and retry.
            self._client.request(
                method, path, params=params, json=json, files=files, data=data,
                headers=self._headers(force_auth=True),
            )
            resp = self._client.request(
                method, path, params=params, json=json, files=files, data=data,
                headers=self._headers(),
            )
        return resp

    @staticmethod
    def _raise(resp: httpx.Response) -> None:
        try:
            body = resp.json()
            msg = body.get("message") or body.get("error") or str(body)
            if body.get("data"):
                msg = f"{msg} {body['data']}"
        except Exception:
            msg = resp.text[:500]
        raise PBError(resp.status_code, str(msg))

    def _record_url(self, collection: str, record_id: str | None = None) -> str:
        base = f"/api/collections/{collection}/records"
        return f"{base}/{record_id}" if record_id else base

    # --- public API ---------------------------------------------------------
    def list(
        self,
        collection: str,
        filter: str | None = None,
        sort: str | None = None,
        per_page: int = 50,
        page: int = 1,
        fields: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"page": page, "perPage": per_page}
        if filter:
            params["filter"] = filter
        if sort:
            params["sort"] = sort
        if fields:
            params["fields"] = fields
        resp = self._request("GET", self._record_url(collection), params=params)
        if resp.status_code != 200:
            self._raise(resp)
        return resp.json().get("items", [])

    def first(
        self,
        collection: str,
        filter: str,
        sort: str | None = None,
    ) -> dict[str, Any] | None:
        items = self.list(collection, filter=filter, sort=sort, per_page=1)
        return items[0] if items else None

    def get(self, collection: str, record_id: str) -> dict[str, Any]:
        resp = self._request("GET", self._record_url(collection, record_id))
        if resp.status_code == 404:
            raise PBError(404, f"{collection}/{record_id} not found")
        if resp.status_code != 200:
            self._raise(resp)
        return resp.json()

    def create(self, collection: str, data: dict[str, Any]) -> dict[str, Any]:
        resp = self._request("POST", self._record_url(collection), json=data)
        if resp.status_code not in (200, 201):
            self._raise(resp)
        return resp.json()

    def update(self, collection: str, record_id: str, data: dict[str, Any]) -> dict[str, Any]:
        resp = self._request("PATCH", self._record_url(collection, record_id), json=data)
        if resp.status_code != 200:
            self._raise(resp)
        return resp.json()

    def create_with_file(
        self,
        collection: str,
        data: dict[str, Any],
        field: str,
        filename: str,
        content: bytes,
        mime: str = "audio/mpeg",
    ) -> dict[str, Any]:
        """Create a record including a file field (multipart POST)."""
        form = {k: self._as_form_value(v) for k, v in data.items() if v is not None}
        files = {field: (filename, content, mime)}
        resp = self._request(
            "POST", self._record_url(collection), data=form, files=files
        )
        if resp.status_code not in (200, 201):
            self._raise(resp)
        return resp.json()

    def upload(
        self,
        collection: str,
        record_id: str,
        field: str,
        filename: str,
        content: bytes,
        mime: str = "audio/mpeg",
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Upload/replace one file field on an existing record (multipart PATCH)."""
        form = {k: self._as_form_value(v) for k, v in (data or {}).items() if v is not None}
        files = {field: (filename, content, mime)}
        resp = self._request(
            "PATCH", self._record_url(collection, record_id), data=form, files=files
        )
        if resp.status_code != 200:
            self._raise(resp)
        return resp.json()

    @staticmethod
    def _as_form_value(value: Any) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "PBClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
