"""Los detectores de duplicados sin base de datos: qué marcan, qué cuentan y dónde se quedan.

Los tests de integración recorren cada detector con un par de filas. Con un
par, un ``continue`` cambiado por ``break``, un contador que asigna en vez de
sumar o un watermark que no avanza no se notan: hacen falta varias filas, y
alguna que el detector tenga que saltarse antes de las buenas. Lo destapó el
muestreo de mutación de 2026-12. Aquí el repositorio y el cursor se sustituyen
para poder dar esas filas sin Postgres.
"""

from __future__ import annotations

from typing import Any

import pytest

import services.dedupe as sd
from db.repositories import dedupe as dedupe_repo


class _Repo:
    """Lo que leen y escriben los detectores, en memoria."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.nuevas: list[dict[str, Any]] = []
        self.otras: list[dict[str, Any]] = []
        self.marcas: list[tuple[str, str, str, float, str]] = []
        self.cursores: dict[str, str] = {}
        self.pedido_desde: list[str] = []
        monkeypatch.setattr(dedupe_repo, "filas_nuevas_de_fuente", self._nuevas)
        monkeypatch.setattr(
            dedupe_repo, "iter_filas_de_otras_fuentes_por_expediente", lambda _f, _e: self.otras
        )
        monkeypatch.setattr(dedupe_repo, "iter_filas_publicables_de_organos", lambda _o: self.otras)
        monkeypatch.setattr(dedupe_repo, "marcar_duplicados", self.marcas.extend)
        monkeypatch.setattr(dedupe_repo, "marcar_duplicados_por_referencia", self.marcas.extend)
        monkeypatch.setattr(sd, "get_cursor", self._get_cursor)
        monkeypatch.setattr(sd, "set_cursor", self._set_cursor)

    def _nuevas(self, _fuente: str, watermark: str) -> list[dict[str, Any]]:
        self.pedido_desde.append(watermark)
        return [f for f in self.nuevas if str(f.get("fecha_extraccion") or "") > watermark]

    def _get_cursor(self, nombre: str) -> dict[str, str] | None:
        valor = self.cursores.get(nombre)
        return {"last_seen_updated": valor} if valor is not None else None

    def _set_cursor(self, nombre: str, *, last_seen_updated: str) -> None:
        self.cursores[nombre] = last_seen_updated


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch) -> _Repo:
    return _Repo(monkeypatch)


def _fila(id_externo: str, **campos: Any) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "fuente": "pscp",
        "organo_contratacion": "Departament de Salut",
        "cpv": "72000000",
        "titulo": "Manteniment del SAP de l'hospital",
        "fecha_publicacion": "2026-05-01",
        "fecha_extraccion": "2026-05-02T00:00:00",
        **campos,
    }


# ── detect_duplicates: el mismo expediente en otra fuente ───────────────────


def test_detect_duplicates_cuenta_cada_par_y_no_se_para_en_la_fila_sin_organo(repo: _Repo) -> None:
    repo.nuevas = [
        _fila("pscp:EXP-0", organo_contratacion=None, fecha_extraccion="2026-05-02T00:00:00"),
        _fila("pscp:EXP-1", fecha_extraccion="2026-05-03T00:00:00"),
        _fila("pscp:EXP-2", fecha_extraccion="2026-05-05T00:00:00"),
        _fila("pscp:EXP-3", cpv="48000000", fecha_extraccion="2026-05-04T00:00:00"),
    ]
    repo.otras = [
        _fila("EXP-1", fuente="placsp", organo_contratacion="Ajuntament de Girona"),
        _fila("EXP-1", fuente="placsp"),
        _fila("EXP-2", fuente="placsp"),
        _fila("EXP-3", fuente="placsp"),
    ]

    resultado = sd.detect_duplicates(fuente="pscp")

    assert resultado.as_dict() == {
        "fuente": "pscp",
        "evaluadas": 4,
        "confirmados": 2,
        "pendientes": 1,
    }
    assert repo.marcas == [
        ("pscp:EXP-1", "EXP-1", "departament de salut|EXP-1|7200", 1.0, "confirmed"),
        ("pscp:EXP-2", "EXP-2", "departament de salut|EXP-2|7200", 1.0, "confirmed"),
        ("pscp:EXP-3", "EXP-3", "departament de salut|EXP-3|4800", 0.8, "pending"),
    ]
    assert resultado.detalles[0] == {
        "duplicada": "pscp:EXP-1",
        "canonica": "EXP-1",
        "confianza": 1.0,
        "status": "confirmed",
    }
    # El watermark avanza hasta la extracción más reciente, no hasta la última leída.
    assert repo.cursores == {"dedupe_pscp": "2026-05-05T00:00:00"}


def test_detect_duplicates_no_relee_lo_que_ya_vio(repo: _Repo) -> None:
    repo.nuevas = [_fila("pscp:EXP-1")]
    repo.otras = [_fila("EXP-1", fuente="placsp")]

    sd.detect_duplicates(fuente="pscp")
    segunda = sd.detect_duplicates(fuente="pscp")

    assert repo.pedido_desde == ["", "2026-05-02T00:00:00"]
    assert segunda.evaluadas == 0


# ── detect_republicaciones: el mismo contrato reemitido con otro id ─────────


def test_las_reemisiones_van_a_revision_contadas_y_con_su_canonica(repo: _Repo) -> None:
    """Todas ``pending``: coincidir en órgano, CPV4, mes y título no basta para confirmar."""
    repo.nuevas = [
        _fila("pscp:sin-titulo", titulo=None, fecha_extraccion="2026-05-02T00:00:00"),
        _fila("pscp:2", fecha_extraccion="2026-05-06T00:00:00"),
        _fila("pscp:3", fecha_extraccion="2026-05-04T00:00:00"),
    ]
    repo.otras = [
        _fila("pscp:1", fecha_extraccion="2026-04-01T00:00:00"),
        _fila("pscp:2"),
        _fila("pscp:3"),
    ]

    resultado = sd.detect_republicaciones(fuente="pscp")

    assert (resultado.evaluadas, resultado.pendientes, resultado.confirmados) == (3, 2, 0)
    assert [(m[0], m[1], m[3], m[4]) for m in repo.marcas] == [
        ("pscp:2", "pscp:1", 0.8, "pending"),
        ("pscp:3", "pscp:1", 0.8, "pending"),
    ]
    assert resultado.detalles[-1] == {
        "duplicada": "pscp:3",
        "canonica": "pscp:1",
        "confianza": 0.8,
        "status": "pending",
    }
    assert repo.cursores == {"republicacion_pscp": "2026-05-06T00:00:00"}


def test_sin_cursor_las_reemisiones_empiezan_donde_se_les_dice(repo: _Repo) -> None:
    sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-05-01")
    repo.cursores["republicacion_pscp"] = "2026-06-01"
    sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-05-01")

    assert repo.pedido_desde == ["2026-05-01", "2026-06-01"]


# ── detect_duplicados_euskadi: el RSS vasco que reenvían las agregadas ──────


def test_cada_gemela_del_rss_vasco_se_confirma_salvo_la_que_taparia_una_licitacion(
    repo: _Repo, monkeypatch: pytest.MonkeyPatch
) -> None:
    pares = [
        {"duplicada": "euskadi_rss:111", "canonica": "agregadas:A", "estado": "PUB"},
        {"duplicada": "euskadi_rss:222", "canonica": "agregadas:B", "estado": "PRE"},
        {"duplicada": "euskadi_rss:333", "canonica": "agregadas:C", "estado": "PUB"},
    ]
    monkeypatch.setattr(dedupe_repo, "gemelas_euskadi_en_agregadas", lambda: pares)

    resultado = sd.detect_duplicados_euskadi()

    assert (resultado.evaluadas, resultado.confirmados) == (3, 2)
    assert repo.marcas == [
        ("euskadi_rss:111", "agregadas:A", "carpeta_euskadi:111", 1.0, "confirmed"),
        ("euskadi_rss:333", "agregadas:C", "carpeta_euskadi:333", 1.0, "confirmed"),
    ]
    assert resultado.detalles[0] == {
        "duplicada": "euskadi_rss:111",
        "canonica": "agregadas:A",
        "confianza": 1.0,
        "status": "confirmed",
    }
