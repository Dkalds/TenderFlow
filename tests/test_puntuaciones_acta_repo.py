"""Repositorio de puntuaciones del acta (v170) y eventos de fila confirmada, contra Postgres."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import psycopg
import pytest

from db.database import connect
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.puntuaciones_acta import (
    ActaStatus,
    PuntuacionesActaRepository,
    PuntuacionNueva,
)
from db.repositories.pursuits import PursuitRepository
from services.puntuaciones_acta import EXTRACTION_VERSION, perfil_por_criterio
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar, sembrar_adjudicacion, sembrar_documento, sembrar_lote
from tests.usuarios import crear_usuario_con_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")

_REPO = PuntuacionesActaRepository()
_VERSION = EXTRACTION_VERSION
_ANTERIOR = "acta-puntuaciones-v0"
_LIC = "placsp:10000141020261:ACTA/2026"
_AHORA = "2026-11-01T10:00:00+00:00"

NIF_PROPIO = "B12345678"  # pragma: allowlist secret
NIF_AJENO = "A87654321"  # pragma: allowlist secret


def _licitacion(id_externo: str, **campos: Any) -> None:
    sembrar_licitacion(id_externo, "Servicio de soporte y mantenimiento", **campos)


def _acta(licitacion_id: str, n: int = 1, status: str = "pending", **campos: Any) -> int:
    documento = {"uri": f"https://placsp.example/a{n}.pdf", "status": status, **campos}
    return sembrar_documento(licitacion_id, tipo="acta", **documento)


@pytest.fixture
def documento() -> int:
    """El acta de ``_LIC``."""
    _licitacion(_LIC)
    return _acta(_LIC)


def _fila(documento_id: int, **cambios: Any) -> PuntuacionNueva:
    base: PuntuacionNueva = {
        "lote_numero": None,
        "licitador_nombre": "ACME SERVICIOS S.L.",
        "licitador_normalizado": "acme servicios",
        "criterio": "Oferta económica",
        "puntos": 45.0,
        "puntos_max": 60.0,
        "es_precio": True,
        "oferta": None,
        "excluida": False,
        "documento_id": documento_id,
        "pagina": 3,
        "cita": "ACME SERVICIOS S.L.  45,00",
    }
    return cast("PuntuacionNueva", {**base, **cambios})


def _guardar(
    licitacion_id: str,
    *filas: PuntuacionNueva,
    status: ActaStatus = "ok",
    version: str = _VERSION,
    error_detail: str | None = None,
    **opciones: Any,
) -> None:
    _REPO.guardar(
        licitacion_id,
        status=status,
        extraction_version=version,
        model="modelo-de-prueba",
        documentos_leidos=1,
        error_detail=error_detail,
        filas=filas,
        **opciones,
    )


def _leidas(licitacion_id: str = _LIC) -> list[dict[str, Any]]:
    filas = [dict(f) for f in _REPO.list_puntuaciones(licitacion_id)]
    assert all(isinstance(f.pop("id"), int) for f in filas)
    return filas


def _attempts(licitacion_id: str = _LIC) -> int:
    with connect() as c:
        fila = c.execute(
            "SELECT attempts FROM acta_extracciones WHERE licitacion_id = %s", (licitacion_id,)
        ).fetchone()
    return int(fila[0])


def test_guardar_reemplaza_el_expediente_y_se_lee_en_el_orden_del_acta(documento: int) -> None:
    escritas = [
        _fila(documento, lote_numero="1", criterio="Oferta económica", pagina=2),
        _fila(documento, lote_numero="1", criterio="Memoria técnica", es_precio=False, pagina=2),
        _fila(
            documento,
            lote_numero="2",
            licitador_nombre="BETA SOLUCIONES SA",
            licitador_normalizado="beta soluciones",
            excluida=True,
            puntos=None,
            puntos_max=None,
            es_precio=None,
            criterio=None,
            pagina=4,
            cita="BETA SOLUCIONES SA  excluida",
        ),
    ]
    _guardar(_LIC, *escritas)
    assert _leidas() == escritas

    _guardar(_LIC, *escritas)
    assert _leidas() == escritas

    otra = _fila(documento, licitador_normalizado="otra", criterio="Mejoras")
    _guardar(_LIC, otra)
    assert _leidas() == [otra]


def test_attempts_cuenta_error_y_sin_tabla_seguidos_y_vuelve_a_cero(documento: int) -> None:
    """``extracted_at`` solo marca las lecturas con una conclusión, que reemplaza a la anterior."""
    assert _REPO.get_extraccion(_LIC) is None
    pasos: list[tuple[ActaStatus, str | None, list[PuntuacionNueva], int, bool]] = [
        ("error", "tiempo agotado", [], 1, False),
        ("sin_tabla", None, [], 2, True),
        ("error", "otra vez", [], 3, False),
        ("ok", None, [_fila(documento)], 0, True),
        ("sin_tabla", None, [], 1, True),
        ("ok", None, [_fila(documento)], 0, True),
        ("sin_acta", None, [], 0, False),
        ("error", "tiempo agotado", [], 1, False),
    ]
    for status, detalle, filas, attempts, con_fecha in pasos:
        _guardar(_LIC, *filas, status=status, error_detail=detalle)

        extraccion = dict(_REPO.get_extraccion(_LIC) or {})
        assert (extraccion.pop("extracted_at") is not None) is con_fecha, status
        assert extraccion == {
            "licitacion_id": _LIC,
            "status": status,
            "extraction_version": _VERSION,
            "model": "modelo-de-prueba",
            "documentos_leidos": 1,
            "error_detail": detalle,
        }
        assert _leidas() == filas
        assert (status, _attempts()) == (status, attempts)


def test_attempts_no_suma_el_error_de_un_intento_que_la_cola_reintentara(documento: int) -> None:
    _guardar(_LIC, status="sin_tabla")
    for _ in range(2):
        _guardar(_LIC, status="error", cuenta_intento=False)
    assert _attempts() == 1


def test_un_fallo_al_releer_no_borra_lo_leido(documento: int) -> None:
    """Queda la lectura anterior con su versión, y el fallo cuenta para el tope."""
    _guardar(_LIC, _fila(documento), version=_ANTERIOR)
    antes = dict(_REPO.get_extraccion(_LIC) or {})

    _guardar(_LIC, status="error", error_detail="proveedor caído")
    _guardar(_LIC, status="error", error_detail="proveedor caído", cuenta_intento=False)

    assert _leidas() == [_fila(documento)]
    assert _REPO.get_extraccion(_LIC) == {**antes, "error_detail": "proveedor caído"}
    assert _attempts() == 1

    _guardar(_LIC, status="sin_tabla")
    assert _leidas() == []


def test_guardar_con_filas_repetidas_se_deshace_y_deja_el_estado_anterior(documento: int) -> None:
    """Dos filas con la misma clave chocan con el índice único: tampoco queda el DELETE previo."""
    _guardar(_LIC, _fila(documento, licitador_normalizado="primera", criterio="Mejoras"))
    antes = _REPO.list_puntuaciones(_LIC), _REPO.get_extraccion(_LIC)
    assert len(antes[0]) == 1

    repetida = _fila(documento, licitador_normalizado="otra", criterio="Mejoras")
    with pytest.raises(psycopg.errors.UniqueViolation):
        _guardar(_LIC, repetida, repetida, status="sin_tabla", version=_ANTERIOR)

    assert (_REPO.list_puntuaciones(_LIC), _REPO.get_extraccion(_LIC)) == antes


def test_tiene_actas_solo_cuenta_documentos_tipo_acta() -> None:
    _licitacion(_LIC)
    sembrar_documento(_LIC, tipo="legal")
    assert _REPO.tiene_actas(_LIC) is False

    _acta(_LIC)
    assert _REPO.tiene_actas(_LIC) is True
    assert _REPO.tiene_actas("no-existe") is False


# ── expedientes_pendientes ──────────────────────────────────────────────────

Equipo = tuple[int, int]


@pytest.fixture
def equipo() -> Equipo:
    return crear_usuario_con_organizacion("equipo@example.test")


def _pursuit(equipo: Equipo, licitacion_id: str) -> int:
    user_id, org_id = equipo
    return insertar(
        "pursuits",
        licitacion_id=licitacion_id,
        organization_id=org_id,
        responsible_user_id=user_id,
        **dict.fromkeys(("identified_at", "created_at", "updated_at"), _AHORA),
    )


def _seguidos(equipo: Equipo, *licitaciones: str, **campos: Any) -> None:
    """Expedientes adjudicados con una oportunidad de ``equipo``."""
    for licitacion_id in licitaciones:
        _licitacion(licitacion_id, **campos)
        _pursuit(equipo, licitacion_id)
        sembrar_adjudicacion(licitacion_id, "ACME SERVICIOS S.L.", nif=NIF_PROPIO)


def _pendientes(**opciones: int) -> list[tuple[str, bool]]:
    """``(expediente, tiene_acta)`` en el orden de la cola: sin intentar, por expediente."""
    filas = _REPO.expedientes_pendientes(extraction_version=_VERSION, **opciones)
    return [(fila["licitacion_id"], fila["tiene_acta"]) for fila in filas]


def test_expedientes_pendientes_solo_con_oportunidad_y_adjudicacion(equipo: Equipo) -> None:
    _seguidos(equipo, "CON-ACTA", "SIN-ACTA")
    _acta("CON-ACTA")
    # Ni otra organización que lo sigue ni otro adjudicatario lo repiten en la cola.
    _pursuit(crear_usuario_con_organizacion("otra@example.test"), "SIN-ACTA")
    sembrar_adjudicacion("SIN-ACTA", "BETA SOLUCIONES SA", nif=NIF_AJENO)

    _licitacion("NADIE-LO-SIGUE")
    sembrar_adjudicacion("NADIE-LO-SIGUE", "ACME SERVICIOS S.L.", nif=NIF_PROPIO)
    _acta("NADIE-LO-SIGUE")
    _licitacion("SIN-ADJUDICAR")
    _pursuit(equipo, "SIN-ADJUDICAR")
    _acta("SIN-ADJUDICAR")

    assert _pendientes() == [("CON-ACTA", True), ("SIN-ACTA", False)]


def test_expedientes_pendientes_solo_de_fuentes_que_ingieren_actas(equipo: Equipo) -> None:
    """De otra fuente, la ficha diría «PLACSP no publicó acta» de lo que PLACSP no lleva."""
    ajenas = [
        "pscp",
        "ted",
        "galicia_rss",
        "placsp_menores",
        "placsp_watched_company_awards",
        "bulkX202610",  # el `_` de `bulk_YYYYMM` no es un comodín
    ]
    for fuente in ("placsp", "placsp_agregadas", "bulk_202610", *ajenas):
        _seguidos(equipo, fuente, fuente=fuente)
    for fuente in ("bulk_202610", *ajenas):
        _acta(fuente)

    assert _pendientes() == [("bulk_202610", True), ("placsp", False), ("placsp_agregadas", False)]


def test_expedientes_pendientes_excluye_la_version_vigente_salvo_error(equipo: Equipo) -> None:
    _seguidos(equipo, "OK", "OK-V0", "ERROR", "SIN-ACTA", "SIN-ACTA-Y-LLEGO")
    _guardar("OK")
    _guardar("OK-V0", version="acta-puntuaciones-v0")
    _guardar("ERROR", status="error")
    _guardar("SIN-ACTA", status="sin_acta")
    _guardar("SIN-ACTA-Y-LLEGO", status="sin_acta")
    _acta("SIN-ACTA-Y-LLEGO")

    assert set(_pendientes()) == {("OK-V0", False), ("ERROR", False), ("SIN-ACTA-Y-LLEGO", True)}


@pytest.mark.parametrize("descarga", ["pending", "extracted"])
def test_lo_leido_con_otra_version_se_relee_aunque_nadie_lo_siga(descarga: str) -> None:
    """Alimenta el perfil de las empresas: sin releerlo quedaría vacío para siempre.

    Lo relee la fase nocturna, que tiene tope, y no la cola, que encolaría el mercado entero.
    """
    for licitacion_id in ("OK-V0", "OK", "SIN-TABLA-V0", "OK-V0-FALLIDA"):
        _licitacion(licitacion_id)
        sembrar_adjudicacion(licitacion_id, "ACME SERVICIOS S.L.", nif=NIF_PROPIO)
        _acta(licitacion_id, status=descarga)
    _guardar("OK-V0", version=_ANTERIOR)
    _guardar("OK")
    _guardar("SIN-TABLA-V0", status="sin_tabla", version=_ANTERIOR)
    _guardar("OK-V0-FALLIDA", version=_ANTERIOR)
    _guardar("OK-V0-FALLIDA", status="error", error_detail="proveedor caído")

    assert _pendientes() == []
    assert _REPO.actas_de_mercado(extraction_version=_VERSION, limit=10) == ["OK-V0"]


def test_expedientes_pendientes_reencola_sin_tabla_con_un_acta_publicable_pendiente(
    equipo: Equipo,
) -> None:
    """La lectura baja 3 actas por pasada: si no hubo tabla y quedan más, vuelve a la cola."""
    _seguidos(equipo, "OTRA-PENDIENTE", "LEIDAS", "ESCANEADA", "OK")
    # Anunciada y no servida todavía: expediente abierto con DOC_CN y sin DOC_CD.
    _seguidos(equipo, "SIN-PUBLICAR", estado="PUB", tipos_anuncio="DOC_CN")
    _acta("OTRA-PENDIENTE", 1, "extracted")
    _acta("OTRA-PENDIENTE", 2, "pending")
    _acta("LEIDAS", 1, "extracted")
    _acta("ESCANEADA", 1, "sin_texto")
    servlet = "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet"
    _acta("SIN-PUBLICAR", uri=f"{servlet}?DocumentIdParam=T")
    _acta("OK", 1, "extracted")
    _acta("OK", 2, "pending")
    for licitacion_id in ("OTRA-PENDIENTE", "LEIDAS", "ESCANEADA", "SIN-PUBLICAR"):
        _guardar(licitacion_id, status="sin_tabla")
    _guardar("OK")

    assert _pendientes() == [("OTRA-PENDIENTE", True)]


def test_expedientes_pendientes_respeta_el_limite_y_prioriza_lo_no_intentado(
    equipo: Equipo,
) -> None:
    _seguidos(equipo, "A-ERROR", "B-NUEVO")
    _guardar("A-ERROR", status="error")
    assert _pendientes(limit=1) == [("B-NUEVO", False)]


def test_expedientes_pendientes_no_reencola_lo_que_llego_al_tope(equipo: Equipo) -> None:
    """Con 3 lecturas seguidas en ``error`` o ``sin_tabla`` no vuelve, ni por versión."""
    _seguidos(equipo, "ERR-2", "ERR-3", "SIN-3", "VIEJA-3")
    _acta("SIN-3", 1, "extracted")
    _acta("SIN-3", 2, "pending")
    for _ in range(2):
        _guardar("ERR-2", status="error")
    for _ in range(3):
        _guardar("ERR-3", status="error")
        _guardar("SIN-3", status="sin_tabla")
        _guardar("VIEJA-3", status="error", version="acta-puntuaciones-v0")

    assert _pendientes() == [("ERR-2", False)]
    assert {lic for lic, _ in _pendientes(max_intentos=4)} == {"ERR-2", "ERR-3", "SIN-3", "VIEJA-3"}


def test_expedientes_pendientes_un_acta_que_cambia_reabre_el_tope(equipo: Equipo) -> None:
    _seguidos(equipo, "LIC-A")
    documento = _acta("LIC-A")
    for _ in range(3):
        _guardar("LIC-A", status="error")
    assert _pendientes() == []

    def cambiar_en(margen: timedelta) -> None:
        with connect() as c:
            c.execute(
                "UPDATE documentos SET updated_at = %s WHERE id = %s",
                ((datetime.now(UTC) + margen).isoformat(), documento),
            )

    # Dentro del minuto de margen (relojes de app y base distintos) no reabre.
    cambiar_en(timedelta(seconds=20))
    assert _pendientes() == []
    cambiar_en(timedelta(minutes=10))
    assert _pendientes() == [("LIC-A", True)]


# ── lo que arma la ficha ────────────────────────────────────────────────────


def test_adjudicatarios_por_lote_trae_el_numero_del_lote() -> None:
    _licitacion(_LIC)
    lote_1, lote_2 = sembrar_lote(_LIC, "1"), sembrar_lote(_LIC, "2")
    sembrar_adjudicacion(_LIC, "ACME SERVICIOS S.L.", nif=NIF_PROPIO, lote_id=lote_1)
    sembrar_adjudicacion(_LIC, "BETA SOLUCIONES SA", nif=NIF_AJENO, lote_id=lote_2)
    # Sin lote resuelto: el número es None, no se inventa.
    sembrar_adjudicacion(_LIC, "GAMMA SL")
    _licitacion("OTRO")
    sembrar_adjudicacion("OTRO", "NO ES DE ESTE EXPEDIENTE", nif=NIF_AJENO)

    assert _REPO.adjudicatarios_por_lote(_LIC) == [
        {"lote_numero": "1", "nombre": "ACME SERVICIOS S.L.", "nif": NIF_PROPIO},
        {"lote_numero": "2", "nombre": "BETA SOLUCIONES SA", "nif": NIF_AJENO},
        {"lote_numero": None, "nombre": "GAMMA SL", "nif": None},
    ]


def _empresa(nombre: str, nif: str) -> int:
    """Una empresa del maestro."""
    with connect() as c:
        fila = c.execute(
            "INSERT INTO empresas (nombre_canonico, nif_canonico) VALUES (%s, %s) "
            "RETURNING empresa_id",
            (nombre, nif),
        ).fetchone()
    return int(fila[0])


def test_nombres_de_organizacion() -> None:
    _, org_id = crear_usuario_con_organizacion("Acme Holding@example.test")
    _, otra_org = crear_usuario_con_organizacion("Ajena Holding@example.test")
    # Sin NIF declarado solo queda su nombre.
    assert _REPO.nombres_de_organizacion(org_id) == ["Acme Holding"]

    OrganizationNifRepository().replace_all(
        org_id,
        nifs=[
            {"nif": NIF_PROPIO, "principal": True, "razon_social": "ACME SERVICIOS DIGITALES SL"},
            # Sin razón social declarada: no aporta nombre (ni uno vacío).
            {"nif": "C11111111", "principal": False},  # pragma: allowlist secret
        ],
    )
    OrganizationNifRepository().replace_all(
        otra_org,
        nifs=[{"nif": NIF_AJENO, "principal": True, "razon_social": "BETA SOLUCIONES SL"}],
    )
    propia = _empresa("ACME SERVICIOS SOCIEDAD LIMITADA", NIF_PROPIO)
    ajena = _empresa("BETA SOLUCIONES SOCIEDAD ANONIMA", NIF_AJENO)
    with connect() as c:
        c.execute(
            "INSERT INTO empresa_aliases (empresa_id, alias_normalizado, fuente, confianza, "
            " created_at) VALUES (%s, %s, 'test', 1.0, %s)",
            (propia, "acme servicios", _AHORA),
        )
    _licitacion(_LIC)
    sembrar_adjudicacion(_LIC, "ACME SERVICIOS S.L.", nif=NIF_PROPIO)
    # Con el NIF publicado de otra forma, pero ya resuelta a la empresa por el maestro.
    sembrar_adjudicacion(_LIC, "ACME SERVICIOS Y CIA SL", nif="B-12345678", empresa_id=propia)
    # Las de otra organización no cuentan, resuelvan por NIF o por empresa.
    sembrar_adjudicacion(_LIC, "BETA SOLUCIONES SA", nif=NIF_AJENO)
    sembrar_adjudicacion(_LIC, "BETA SOLUCIONES Y CIA", nif="A-87654321", empresa_id=ajena)

    assert sorted(_REPO.nombres_de_organizacion(org_id)) == [
        "ACME SERVICIOS DIGITALES SL",  # organization_nifs.razon_social
        "ACME SERVICIOS S.L.",  # adjudicaciones.nombre del NIF declarado
        "ACME SERVICIOS SOCIEDAD LIMITADA",  # empresas.nombre_canonico
        "ACME SERVICIOS Y CIA SL",  # adjudicaciones.nombre por empresa_id
        "Acme Holding",  # organizations.name
        "acme servicios",  # empresa_aliases.alias_normalizado
    ]


def test_fila_acta_events_en_orden(equipo: Equipo) -> None:
    user_id, org_id = equipo
    otro_usuario, otra_org = otro_equipo = crear_usuario_con_organizacion("otro@example.test")
    _licitacion(_LIC)
    pursuit_id, otra_pursuit = _pursuit(equipo, _LIC), _pursuit(otro_equipo, _LIC)
    repo = PursuitRepository()
    assert repo.fila_acta_events(org_id, pursuit_id) == []

    primero = {"lote_numero": None, "licitador_normalizado": "acme servicios"}
    segundo = {"lote_numero": "2", "licitador_normalizado": "beta soluciones"}
    propio: Any = {
        "organization_id": org_id,
        "pursuit_id": pursuit_id,
        "actor_user_id": user_id,
    }
    repo.append_fila_acta_event(**propio, payload=primero)
    # Otro tipo de evento del mismo ledger, y el de otra organización: ninguno cuenta.
    repo.append_kit_event(**propio, payload={"item": "dnie", "marcado": True})
    repo.append_fila_acta_event(
        organization_id=otra_org,
        pursuit_id=otra_pursuit,
        actor_user_id=otro_usuario,
        payload={"lote_numero": None, "licitador_normalizado": "ajena"},
    )
    repo.append_fila_acta_event(**propio, payload=segundo)

    eventos = repo.fila_acta_events(org_id, pursuit_id)

    assert [json.loads(e["payload_json"]) for e in eventos] == [primero, segundo]
    assert {e["actor_user_id"] for e in eventos} == {user_id}
    assert all(e["created_at"] for e in eventos)
    assert PursuitRepository.FILA_ACTA_EVENT_TYPE == "fila_acta_confirmada"


def test_perfil_por_criterio_casa_la_empresa_por_sus_nombres() -> None:
    """El acta escribe «S.L.»; el maestro, «SOCIEDAD LIMITADA»: casan normalizados."""
    empresa_id = _empresa("ACME SERVICIOS SOCIEDAD LIMITADA", NIF_AJENO)
    for licitacion_id in ("PERFIL-0", "PERFIL-1", "PERFIL-2"):
        _licitacion(licitacion_id)
        documento = _acta(licitacion_id)
        tecnica = {"criterio": "Memoria técnica", "es_precio": False, "puntos_max": 40.0}
        _guardar(
            licitacion_id,
            _fila(documento, licitador_normalizado="ACME SERVICIOS", puntos=30.0),
            _fila(documento, licitador_normalizado="ACME SERVICIOS", puntos=20.0, **tecnica),
            _fila(documento, licitador_normalizado="BETA SOLUCIONES", puntos=60.0),
        )

    perfil = perfil_por_criterio([empresa_id])

    assert perfil is not None
    assert (perfil.actas, perfil.excluida) == (3, 0)
    assert (perfil.precio.pct_medio, perfil.tecnica.pct_medio) == (50.0, 50.0)
    assert perfil_por_criterio([empresa_id + 999]) is None

    # Lo leído con otras reglas no cuenta hasta que se relee.
    _guardar(
        "PERFIL-0", _fila(documento, licitador_normalizado="ACME SERVICIOS"), version=_ANTERIOR
    )
    perfil = perfil_por_criterio([empresa_id])
    assert perfil is not None and perfil.actas == 2
