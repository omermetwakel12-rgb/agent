"""Minimal Supabase REST client built on the standard library.

The SDKs pull in a websocket stack and a full auth client; the edge deployment
only needs five verbs against PostgREST. This module speaks them with
``urllib.request`` so the backend keeps zero third-party dependencies.

Credentials come from the environment, never from code:

* ``SUPABASE_URL`` - project URL, e.g. ``https://abcd.supabase.co``
* ``SUPABASE_SERVICE_ROLE_KEY`` - server key, bypasses row level security
* ``SUPABASE_KEY`` - fallback, usually the anon key

A missing URL or key is not fatal: :meth:`SupabaseClient.available` reports why,
and every call raises :class:`SupabaseUnavailable` so offline callers can fall
back to local storage instead of crashing.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

Transport = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]

DEFAULT_TIMEOUT = 20.0


class SupabaseError(RuntimeError):
    """The server answered, but with a non-2xx status."""

    def __init__(self, status: int, message: str, payload: Any = None) -> None:
        self.status = status
        self.payload = payload
        super().__init__(f"supabase {status}: {message}")


class SupabaseUnavailable(RuntimeError):
    """No usable credentials or the network failed before a response."""


def _urllib_transport(
    url: str, method: str, headers: dict, body: bytes | None, timeout: float
) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:  # 4xx/5xx still carry a JSON reason
        return int(exc.code), exc.read()
    except urllib.error.URLError as exc:
        raise SupabaseUnavailable(f"network error: {exc.reason}") from exc
    except OSError as exc:
        raise SupabaseUnavailable(f"network error: {exc}") from exc


def _encode_filters(filters: dict[str, Any] | None) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for column, value in (filters or {}).items():
        if isinstance(value, str) and value.split(".")[0] in {
            "eq",
            "neq",
            "gt",
            "gte",
            "lt",
            "lte",
            "like",
            "ilike",
            "is",
            "in",
            "cs",
            "cd",
            "not",
        }:
            pairs.append((column, value))
        elif value is None:
            pairs.append((column, "is.null"))
        elif isinstance(value, bool):
            pairs.append((column, f"eq.{'true' if value else 'false'}"))
        elif isinstance(value, (list, tuple, set)):
            items = ",".join(str(item) for item in value)
            pairs.append((column, f"in.({items})"))
        else:
            pairs.append((column, f"eq.{value}"))
    return pairs


class SupabaseClient:
    """Thin PostgREST wrapper with injectable transport for tests."""

    def __init__(
        self,
        url: str | None = None,
        key: str | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        transport: Transport | None = None,
    ) -> None:
        self.url = (url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
        self.key = (
            key
            or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
            or os.environ.get("SUPABASE_KEY")
            or os.environ.get("SUPABASE_ANON_KEY")
            or ""
        )
        self.timeout = float(timeout)
        self._transport: Transport = transport or _urllib_transport

    # -- availability -----------------------------------------------------
    def available(self) -> tuple[bool, str]:
        if not self.url:
            return False, "SUPABASE_URL is not set"
        if not self.url.startswith("https://") and not self.url.startswith("http://"):
            return False, f"SUPABASE_URL is not an http(s) URL: {self.url[:32]}"
        if not self.key:
            return False, "no Supabase key set (SUPABASE_SERVICE_ROLE_KEY or SUPABASE_KEY)"
        return True, f"rest endpoint {self.url}"

    def _require(self) -> None:
        ok, why = self.available()
        if not ok:
            raise SupabaseUnavailable(why)

    # -- transport --------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        params: list[tuple[str, str]] | None = None,
        body: Any = None,
        prefer: str | None = None,
    ) -> Any:
        self._require()
        url = f"{self.url}/rest/v1/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params, safe='(),.*')}"
        headers = {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        status, raw = self._transport(url, method.upper(), headers, payload, self.timeout)
        parsed: Any = None
        if raw:
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = raw.decode("utf-8", "replace")
        if status >= 300:
            reason = parsed.get("message") if isinstance(parsed, dict) else str(parsed)
            raise SupabaseError(status, reason or "request failed", parsed)
        return parsed

    # -- verbs ------------------------------------------------------------
    def select(
        self,
        table: str,
        *,
        columns: str = "*",
        filters: dict[str, Any] | None = None,
        order: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[dict]:
        params = [("select", columns)]
        params.extend(_encode_filters(filters))
        if order:
            params.append(("order", order))
        if limit is not None:
            params.append(("limit", str(int(limit))))
        if offset is not None:
            params.append(("offset", str(int(offset))))
        result = self._request("GET", table, params=params)
        return result if isinstance(result, list) else []

    def insert(self, table: str, rows: list[dict] | dict, *, returning: bool = True) -> list[dict]:
        body = rows if isinstance(rows, list) else [rows]
        prefer = "return=representation" if returning else "return=minimal"
        result = self._request("POST", table, body=body, prefer=prefer)
        return result if isinstance(result, list) else []

    def upsert(
        self,
        table: str,
        rows: list[dict] | dict,
        *,
        on_conflict: str | None = None,
        returning: bool = True,
    ) -> list[dict]:
        body = rows if isinstance(rows, list) else [rows]
        prefer = "resolution=merge-duplicates"
        prefer += ",return=representation" if returning else ",return=minimal"
        params = [("on_conflict", on_conflict)] if on_conflict else None
        result = self._request("POST", table, params=params, body=body, prefer=prefer)
        return result if isinstance(result, list) else []

    def update(
        self, table: str, values: dict, *, filters: dict[str, Any], returning: bool = True
    ) -> list[dict]:
        params = _encode_filters(filters)
        prefer = "return=representation" if returning else "return=minimal"
        result = self._request("PATCH", table, params=params, body=values, prefer=prefer)
        return result if isinstance(result, list) else []

    def delete(self, table: str, *, filters: dict[str, Any], returning: bool = False) -> list[dict]:
        params = _encode_filters(filters)
        prefer = "return=representation" if returning else "return=minimal"
        result = self._request("DELETE", table, params=params, prefer=prefer)
        return result if isinstance(result, list) else []

    def rpc(self, function: str, args: dict | None = None) -> Any:
        return self._request("POST", f"rpc/{function}", body=args or {})
