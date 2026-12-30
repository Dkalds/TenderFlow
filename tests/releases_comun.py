"""Las Releases de GitHub de mentira para los tests de artefactos de modelo.

Sustituyen a ``shared.release_assets.pinned_https_request``, que es la red: lo que
queda por encima —localizar el asset, bajarlo, verificarlo— es el código real.
"""

from __future__ import annotations

import json
from typing import Any

API = "https://api.github.com/repos/Dkalds/TenderFlow/releases"


class _Respuesta:
    """Doble mínimo de ``PinnedHttpsResponse`` (200 con cuerpo, o un status)."""

    def __init__(self, status_code: int = 200, body: bytes = b"") -> None:
        self.status_code = status_code
        self.headers: dict[str, str] = {}
        self._body = body

    def raise_for_status(self) -> None:
        if self.status_code >= 300:
            raise RuntimeError(f"Pinned HTTPS response status {self.status_code}")

    def iter_content(self, chunk_size: int = 8192) -> Any:
        yield self._body

    def __enter__(self) -> _Respuesta:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class GitHubFalso:
    """Responde por URL: JSON, o los bytes tal cual; lo no configurado es 404."""

    def __init__(self, rutas: dict[str, object]) -> None:
        self.rutas = rutas
        self.urls: list[str] = []

    def __call__(self, _method: str, url: str, **_kwargs: object) -> _Respuesta:
        self.urls.append(url)
        respuesta = self.rutas.get(url)
        if respuesta is None:
            return _Respuesta(status_code=404)
        if isinstance(respuesta, bytes):
            return _Respuesta(body=respuesta)
        return _Respuesta(body=json.dumps(respuesta).encode())
