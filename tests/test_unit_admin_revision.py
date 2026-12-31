"""Rutas de ``/admin/revision``: colas del dato y panel de verdad, sin BD.

El recorrido con BD está en ``tests/test_escenario_revision_datos.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi import HTTPException, Response

import api.routes.admin_revision as ruta_mod
from api.pagination import PageParams
from services.organos import DecisionRevision
from services.precalculo import Precalculo
from services.verdad_dominio import UMBRAL_UTE, MetricaVerdad, SeccionVerdad, resumir

ADMIN = {"user_id": 3, "email": "admin@example.com", "is_admin": True}


@pytest.fixture()
def auditoria(monkeypatch) -> list[dict[str, Any]]:
    eventos: list[dict[str, Any]] = []
    monkeypatch.setattr(ruta_mod, "log_event", lambda **kw: eventos.append(kw))
    return eventos


@pytest.fixture()
def decidir_duplicado(monkeypatch, auditoria):
    """Decide sobre un duplicado, sin alias que resolver (``api.identidad.id_vigente``)."""

    async def _sin_alias(id_licitacion: str, _response: object) -> str:
        return id_licitacion

    monkeypatch.setattr(ruta_mod, "id_vigente", _sin_alias)

    def _decidir(aceptar: bool = True) -> Any:
        return asyncio.run(
            ruta_mod.resolver_duplicado(
                id_externo="ted:1-2026",
                body=ruta_mod.RevisionDecision(aceptar=aceptar),
                response=Response(),
                admin=ADMIN,
            )
        )

    return _decidir


# ── Duplicados ──────────────────────────────────────────────────────────────


def test_listado_de_duplicados_mapea_las_dos_filas(monkeypatch) -> None:
    fila = {
        "licitacion_id": "pscp:EXP-1",
        "canonical_id": "EXP-1",
        "clave_match": "org|7200|2026-05|titulo",
        "confianza": 0.8,
        "detectado_en": "2026-10-01T00:00:00+00:00",
        "titulo": "Contrato B",
        "fuente": "pscp",
        "organo": "Ajuntament",
        "fecha_publicacion": "2026-05-01",
        "importe": 1000.0,
        "titulo_canonica": "Contrato A",
        "fuente_canonica": "placsp",
        "organo_canonica": "Ajuntament",
        "fecha_publicacion_canonica": "2026-05-01",
        "importe_canonica": None,
    }
    pedido: list[tuple[int, dict[str, object]]] = []

    def _pendientes(limit: int, **kw: object) -> list[dict[str, object]]:
        pedido.append((limit, kw))
        return [fila]

    monkeypatch.setattr(ruta_mod, "pendientes_de_revision", _pendientes)
    monkeypatch.setattr(ruta_mod, "revisables_count", lambda **_kw: 140)

    res = asyncio.run(
        ruta_mod.listar_duplicados(
            page=PageParams(limit=50, offset=100), estado="rejected", q="EXP", _admin=ADMIN
        )
    )

    assert (res.total, res.limit, res.offset) == (140, 50, 100)
    assert pedido == [(50, {"offset": 100, "estado": "rejected", "buscar": "EXP"})]
    [item] = res.items
    assert item.licitacion_id == "pscp:EXP-1" and item.canonical_id == "EXP-1"
    assert item.fuente_canonica == "placsp" and item.importe_canonica is None


def test_un_fallo_al_olvidar_el_total_no_tira_la_decision(monkeypatch, decidir_duplicado) -> None:
    """Un 500 aquí haría reintentar una decisión ya guardada, que respondería 404."""

    def _sin_bd(_self: object) -> None:
        raise ConnectionError("sin base")

    monkeypatch.setattr(ruta_mod, "invalidate_function", lambda _ns, _nombre: None)
    monkeypatch.setattr(Precalculo, "olvidar", _sin_bd)
    monkeypatch.setattr(ruta_mod, "resolver_pendiente", lambda *_a, **_kw: True)

    assert decidir_duplicado().estado == "confirmed"


@pytest.mark.parametrize(("aceptar", "estado"), [(True, "confirmed"), (False, "rejected")])
def test_resolver_duplicado_audita_con_el_id_del_admin(
    monkeypatch, auditoria, decidir_duplicado, aceptar: bool, estado: str
) -> None:
    llamadas: list[tuple[str, bool, str]] = []

    def _resolver(lid: str, *, accept: bool, resolved_by: str) -> bool:
        llamadas.append((lid, accept, resolved_by))
        return True

    # Lo cacheado que enseña la fila decidida; el total, contra la BD, en CU-20.
    tirado: list[str] = []
    monkeypatch.setattr(ruta_mod, "invalidate_function", lambda _ns, nombre: tirado.append(nombre))
    monkeypatch.setattr(Precalculo, "olvidar", lambda self: tirado.append(self.metrica))
    monkeypatch.setattr(ruta_mod, "resolver_pendiente", _resolver)

    res = decidir_duplicado(aceptar)

    assert res.estado == estado
    assert res.detalle
    assert llamadas == [("ted:1-2026", aceptar, "3")]
    assert tirado == ["quality", "get_perfil", "ls_total"]
    assert auditoria == [
        {
            "event_type": "dedupe.review_resolved",
            "actor": "3",
            "user_id": 3,
            "resource": "licitacion_duplicada:ted:1-2026",
            "detail": f"estado={estado}",
        }
    ]


def test_duplicado_ya_resuelto_es_404_y_no_se_audita(
    monkeypatch, auditoria, decidir_duplicado
) -> None:
    monkeypatch.setattr(ruta_mod, "resolver_pendiente", lambda *_a, **_k: False)

    with pytest.raises(HTTPException) as exc:
        decidir_duplicado()

    assert exc.value.status_code == 404
    assert auditoria == []


# ── Órganos ─────────────────────────────────────────────────────────────────


def _decidir_organo(aceptar: bool) -> Any:
    return asyncio.run(
        ruta_mod.resolver_organo(
            revision_id=4, body=ruta_mod.RevisionDecision(aceptar=aceptar), admin=ADMIN
        )
    )


def test_listado_de_organos_trae_el_candidato(monkeypatch) -> None:
    fila = {
        "id": 4,
        "nombre_original": "Ayto. de Villanueva",
        "alias_normalizado": "ayto villanueva",
        "dir3": None,
        "candidato_organo_id": 9,
        "candidato_nombre": "Ayuntamiento de Villanueva",
        "score": 0.9,
        "status": "pending",
        "resolved_by": None,
        "resolved_at": None,
        "created_at": "2026-10-01T00:00:00+00:00",
    }
    decidida = {
        **fila,
        "id": 5,
        "status": "rejected",
        "resolved_by": "auto:sin_evidencia",
        "resolved_at": "2026-12-26T08:00:00+00:00",
    }
    monkeypatch.setattr(ruta_mod, "listar_pendientes", lambda limit: [fila, decidida])
    monkeypatch.setattr(ruta_mod, "revision_pendiente_count", lambda: 1)

    res = asyncio.run(ruta_mod.listar_organos(limit=50, _admin=ADMIN))

    assert res.total == 1
    assert res.items[0].candidato_nombre == "Ayuntamiento de Villanueva"
    assert res.items[0].score == pytest.approx(0.9)
    # Lo que decidió una regla se ve con su regla, para poder cambiarlo.
    assert [(i.estado, i.regla) for i in res.items] == [
        ("pending", None),
        ("rejected", "sin_evidencia"),
    ]


def test_resolver_organo_dice_que_paso_y_lo_audita(monkeypatch, auditoria) -> None:
    monkeypatch.setattr(
        ruta_mod,
        "decidir_revision",
        lambda rid, *, aceptar, resolved_by: DecisionRevision(
            organo_id=12, organo_nuevo=not aceptar, filas_asignadas=40
        ),
    )

    res = _decidir_organo(aceptar=False)

    assert res.estado == "rejected"
    assert res.organo_id == 12 and res.organo_nuevo is True and res.filas_asignadas == 40
    assert "40" in res.detalle
    assert auditoria == [
        {
            "event_type": "organo.review_resolved",
            "actor": "3",
            "user_id": 3,
            "resource": "organo_review:4",
            "detail": "estado=rejected organo_id=12 filas=40",
        }
    ]


def test_organo_ya_resuelto_es_404(monkeypatch, auditoria) -> None:
    monkeypatch.setattr(ruta_mod, "decidir_revision", lambda *_a, **_k: None)

    with pytest.raises(HTTPException) as exc:
        _decidir_organo(aceptar=True)

    assert exc.value.status_code == 404
    assert auditoria == []


# ── Verdad del dato ─────────────────────────────────────────────────────────


def test_verdad_junta_secciones_y_violaciones(monkeypatch) -> None:
    datos = {"ute": {"pct_filas_afectadas": 9.0}}
    medido_en = "2026-12-26T00:28:00+00:00"
    metrica = MetricaVerdad("Filas afectadas", 9.0, "%", 0.02, True, "9 de 10")
    monkeypatch.setattr(ruta_mod, "medir_bd_precalculado", lambda: (medido_en, datos))
    # Los umbrales vigentes, no los de partida: son con los que avisa el correo.
    valen = {"ute/pct_filas_afectadas": UMBRAL_UTE}
    monkeypatch.setattr(ruta_mod, "vigentes", lambda: valen)
    monkeypatch.setattr(
        ruta_mod, "evaluar", lambda d, v: ["UTE: demasiado"] if (d, v) == (datos, valen) else []
    )
    monkeypatch.setattr(ruta_mod, "resumir", lambda d, v: [SeccionVerdad("ute", "UTE", (metrica,))])

    res = ruta_mod.medir_verdad()

    assert res.violaciones == ["UTE: demasiado"]
    [seccion] = res.secciones
    assert seccion.estado == "violacion"
    assert seccion.metricas[0].supera is True and seccion.metricas[0].detalle == "9 de 10"
    # La hora de la medición guardada, no la de la petición.
    assert res.medido_en == medido_en


def test_los_reportes_llegan_con_su_comentario_y_el_total(monkeypatch) -> None:
    fila = {
        "id": 9,
        "expediente": "2026/LIC/1",
        "tipo": "importe",
        "nota": "",
        "created_at": "2026-12-01T10:00:00+00:00",
        "titulo": None,
        "fuente": None,
        "estado": "corregido",
        # El id de quien lo cerró a mano: no sale en la respuesta.
        "resuelto_por": "3",
        "resuelto_en": "2026-12-02T10:00:00+00:00",
    }

    class _Repo:
        def reportes(self, *, prefijo: str, limit: int) -> list[dict[str, Any]]:
            assert (prefijo, limit) == ("reporte:", 1)
            return [fila]

        def contar_reportes(self, *, prefijo: str) -> tuple[int, int, int]:
            assert prefijo == "reporte:"
            return 6, 2, 1

    monkeypatch.setattr(ruta_mod, "_feedback", _Repo())

    res = asyncio.run(ruta_mod.listar_reportes(limit=1, _admin=ADMIN))

    assert (res.total, res.abiertos, res.por_decidir) == (6, 2, 1)
    [item] = res.items
    assert (item.licitacion_id, item.tipo, item.titulo) == ("2026/LIC/1", "importe", None)
    # Una nota vacía es «no dejó comentario», no un comentario en blanco.
    assert item.comentario is None
    assert (item.estado, item.regla) == ("corregido", None)


def test_el_detalle_de_la_baja_se_redondea() -> None:
    baja = {
        "pct_excluidas": 4.85,
        "baja_media_pct": 12.238355816226784,
        "n_excluidas": 280,
        "n_pares": 5770,
    }
    [seccion] = [s for s in resumir({"baja": baja}) if s.clave == "baja"]

    [metrica] = seccion.metricas
    assert (metrica.etiqueta, metrica.valor, metrica.unidad) == ("Fuera de la baja", 4.85, "%")
    assert metrica.detalle == "280 de 5770 con presupuesto · baja media de las demás: 12,24 %"


def test_invalidar_calidad_tira_la_cache_de_quality(monkeypatch) -> None:
    llamadas: list[tuple[str, str]] = []
    monkeypatch.setattr(ruta_mod, "invalidate_function", lambda ns, fn: llamadas.append((ns, fn)))

    ruta_mod._invalidar_calidad()

    assert llamadas == [("analytics", "quality")]
