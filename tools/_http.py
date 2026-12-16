"""Stdlib-only HTTP helper (`urllib.request`) for Dataverse & Power Automate scripts.

Provides a minimal `requests`-compatible response object so operational tools
(`deploy_solution.py`, `cleanup_eval_data.py`, `verify_env_health.py`,
`verify_eval_writes.py`, `tdd_pretest.py`) run cleanly with stock macOS `python3`
without requiring third-party packages.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class HttpResponse:
    status_code: int
    text: str
    headers: dict[str, str]

    def json(self) -> Any:
        return json.loads(self.text) if self.text else {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}: {self.text[:600]}")


def request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    json_body: Any = None,
    timeout: int = 60,
) -> HttpResponse:
    if params:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}{urllib.parse.urlencode(params, quote_via=urllib.parse.quote)}"
    hdrs = dict(headers or {})
    data: bytes | None = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif method.upper() in ("POST", "PATCH", "PUT"):
        data = b""
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return HttpResponse(resp.status, raw, dict(resp.headers.items()))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return HttpResponse(exc.code, raw, dict(exc.headers.items()) if exc.headers else {})


def get(url: str, **kwargs: Any) -> HttpResponse:
    return request("GET", url, **kwargs)


def post(url: str, **kwargs: Any) -> HttpResponse:
    return request("POST", url, **kwargs)


def patch(url: str, **kwargs: Any) -> HttpResponse:
    return request("PATCH", url, **kwargs)


def put(url: str, **kwargs: Any) -> HttpResponse:
    return request("PUT", url, **kwargs)


def delete(url: str, **kwargs: Any) -> HttpResponse:
    return request("DELETE", url, **kwargs)
