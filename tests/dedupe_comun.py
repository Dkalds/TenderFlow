"""Montajes de los tests del dedupe: su repositorio en memoria y filas y marcas en Postgres."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

import services.dedupe as sd
from db.database import connect
from db.repositories import dedupe as dedupe_repo
from db.sql_fragments import plegar_organo
from tests.escenarios import sembrar_licitacion


class RepoEnMemoria:
    """Lo que leen y escriben los detectores, sin Postgres."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.nuevas: list[dict[str, Any]] = []
        self.otras: list[dict[str, Any]] = []
        self.candidatas: list[dict[str, Any]] = []
        self.por_id: dict[str, dict[str, Any]] = {}
        self.confirmadas: dict[str, str] = {}
        self.pendientes: dict[str, str] = {}
        self.visibles: set[str] = set()
        self.anuladas: dict[str, dict[str, Any]] = {}
        self.anuladas_pedidas: list[list[str]] = []
        self.marcas: list[tuple[str, str, str, float, str]] = []
        self.cursores: dict[str, str] = {}
        self.pedido_desde: list[str] = []
        self.referencias_pedidas: list[tuple[str, list[str], list[str], list[str]]] = []
        parches = {
            "filas_nuevas_de_fuente": self._nuevas,
            "iter_filas_de_otras_fuentes_por_expediente": lambda _f, _e: self.otras,
            "iter_filas_publicables_de_organos": self._publicables,
            "iter_candidatas_por_referencia": self._por_referencia,
            "filas_por_id": lambda ids: [self.por_id[i] for i in ids if i in self.por_id],
            "es_canonica_visible": lambda canonica: canonica in self.visibles,
            "canonical_for": self._canonica,
            "canonicas_de": self._canonicas,
            "retirar_rechazos_automaticos": lambda _pares: None,
            "marcar_duplicados": self.marcas.extend,
            "marcar_duplicados_por_referencia": self.marcas.extend,
            "retirar_marcas_por_valor": lambda _ids: 0,
            "canonicas_de_id_evl_escondidos": self._anuladas,
        }
        for nombre, funcion in parches.items():
            monkeypatch.setattr(dedupe_repo, nombre, funcion)
        monkeypatch.setattr(sd, "adjudicatarios_de", lambda _ids: {})
        monkeypatch.setattr(sd, "get_cursor", self._get_cursor)
        monkeypatch.setattr(sd, "set_cursor", self._set_cursor)

    def _nuevas(self, _fuente: str, watermark: str) -> list[dict[str, Any]]:
        self.pedido_desde.append(watermark)
        if not watermark:
            return list(self.nuevas)
        return [f for f in self.nuevas if str(f.get("fecha_extraccion") or "") > watermark]

    def _por_referencia(
        self,
        fuente: str,
        expedientes: Sequence[str],
        id_evls: Sequence[str],
        procedimientos: Sequence[str],
        _euros: Sequence[float],
    ) -> list[dict[str, Any]]:
        self.referencias_pedidas.append(
            (fuente, list(expedientes), list(id_evls), list(procedimientos))
        )
        return self.candidatas

    def _anuladas(self, _fuente: str, id_evls: Sequence[str]) -> dict[str, dict[str, Any]]:
        self.anuladas_pedidas.append(list(id_evls))
        return {e: c for e, c in self.anuladas.items() if e in id_evls}

    def _publicables(self, organos: Sequence[str]) -> list[dict[str, Any]]:
        return [f for f in self.otras if plegar_organo(f.get("organo_contratacion")) in organos]

    def _canonica(self, licitacion_id: str, *, solo_confirmadas: bool) -> str | None:
        if licitacion_id in self.confirmadas:
            return self.confirmadas[licitacion_id]
        return None if solo_confirmadas else self.pendientes.get(licitacion_id)

    def _canonicas(self, ids: Sequence[str], *, solo_confirmadas: bool) -> dict[str, str]:
        return {
            i: canonica
            for i in ids
            if (canonica := self._canonica(i, solo_confirmadas=solo_confirmadas)) is not None
        }

    def _get_cursor(self, nombre: str) -> dict[str, str] | None:
        valor = self.cursores.get(nombre)
        return {"last_seen_updated": valor} if valor is not None else None

    def _set_cursor(self, nombre: str, *, last_seen_updated: str) -> None:
        self.cursores[nombre] = last_seen_updated


def sembrar(*filas: dict[str, Any]) -> None:
    for fila in filas:
        sembrar_licitacion(**{"titulo": f"Contrato {fila['id_externo']}", **fila})


def marcar(
    duplicada: str, canonica: str, status: str = "confirmed", *, resolved_at: str | None = None
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, clave_match, "
            " confianza, status, resolved_at) VALUES (%s, %s, 'x', 1.0, %s, %s)",
            (duplicada, canonica, status, resolved_at),
        )


def marcas() -> dict[str, tuple[str, str, str]]:
    """``duplicada -> (canónica, status, clave)`` de ``licitaciones_duplicados``."""
    with connect() as c:
        filas = c.execute(
            "SELECT licitacion_id, canonical_id, status, clave_match FROM licitaciones_duplicados"
        ).fetchall()
    return {fila[0]: (fila[1], fila[2], fila[3]) for fila in filas}
