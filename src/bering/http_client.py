"""HTTP client used by the prior-art checker. Tests inject a fake client."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Protocol

DEFAULT_USER_AGENT = "Bering/0.1.0 (https://github.com/fitzyracing1/bering)"
DEFAULT_TIMEOUT = 15.0


class HttpError(RuntimeError):
    def __init__(self, url: str, status: int, body: str = "") -> None:
        self.url = url
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status} for {url}")


class HttpClient(Protocol):
    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any: ...

    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str: ...


class UrlLibHttpClient:
    """Production client. Tests should not construct this object."""

    def __init__(
        self,
        timeout: float = DEFAULT_TIMEOUT,
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent

    def _open(self, url: str, headers: dict[str, str] | None) -> bytes:
        merged = {"User-Agent": self.user_agent}
        if headers:
            merged.update(headers)
        request = urllib.request.Request(url, headers=merged)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            raise HttpError(url, int(exc.code), body) from exc

    def get_json(self, url: str, headers: dict[str, str] | None = None) -> Any:
        return json.loads(self._open(url, headers).decode("utf-8"))

    def get_text(self, url: str, headers: dict[str, str] | None = None) -> str:
        return self._open(url, headers).decode("utf-8")
