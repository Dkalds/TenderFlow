"""Seguimiento unificado (`follows`, ADR-031), contra Postgres.

La forma de la tabla, la escritura doble desde las tres tablas de origen, lo que
`follows` añade (órganos, CPV y «¿quién sigue esto?»), la paridad y la caducidad.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest

from db import radar_dismissals
from db.repositories import follows as repo
from db.repositories.organizations import OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry, remove_entry
from scripts.check_follows_paridad import medir
from tests.analitica_comun import iso
from tests.escenarios import sembrar_licitacion
from tests.follows_comun import Seguidor, crear_empresa, crear_seguidor, favorito_sin_reflejar


@pytest.fixture()
def quien(db: ModuleType) -> Seguidor:
    return crear_seguidor("seguidor@example.test")


def _registrar(quien: Seguidor, target_type: str, target_id: str, **campos: Any) -> dict[str, Any]:
    fila = repo.registrar(
        user_id=quien.user_id,
        organization_id=quien.organization_id,
        target_type=target_type,
        target_id=target_id,
        **campos,
    )
    assert fila is not None
    return fila


def _seguidos(quien: Seguidor, **filtros: Any) -> list[tuple[str, str]]:
    filas, _total = repo.listar_con_total(
        user_id=quien.user_id, organization_id=quien.organization_id, **filtros
    )
    return [(f["target_type"], f["target_id"]) for f in filas]


def _cuadran() -> bool:
    return all(d.faltan == d.sobran == 0 for d in medir())


def test_la_enumeracion_de_target_type_la_sostiene_la_base(db: ModuleType) -> None:
    """El `CHECK`, no solo el patrón del DTO: también protege de un script o de psql."""
    with pytest.raises(Exception, match=r"check|constraint|violat"), db.connect() as c:
        c.execute(
            "INSERT INTO follows (user_key, target_type, target_id) VALUES ('k', 'planeta', 'X')"
        )


def test_seguir_y_descartar_lo_mismo_conviven(quien: Seguidor) -> None:
    """El `UNIQUE` lleva `kind`: descartar en el radar y tener en favoritos son dos gestos."""
    seguido = _registrar(quien, "licitacion", "LIC-DOS")
    descartado = _registrar(quien, "licitacion", "LIC-DOS", kind="descartar")
    assert seguido["id"] != descartado["id"]


def test_registrar_es_idempotente_y_mueve_la_caducidad(quien: Seguidor) -> None:
    """Volver a posponer algo ya pospuesto tiene que mover `hasta`."""
    primero, segundo = (
        _registrar(quien, "licitacion", "LIC-POSP", kind="descartar", hasta=iso(dias))
        for dias in (7, 30)
    )
    assert primero["id"] == segundo["id"]
    assert segundo["hasta"] != primero["hasta"]


def test_el_favorito_deja_fila_en_follows(quien: Seguidor) -> None:
    sembrar_licitacion("LIC-FAV", "Expediente")

    WatchlistRepository().add_item(quien.user_id, "LIC-FAV", quien.organization_id, "private")
    assert _seguidos(quien) == [("licitacion", "LIC-FAV")]

    WatchlistRepository().remove_item(quien.user_id, "LIC-FAV", quien.organization_id)
    assert _seguidos(quien) == []


def test_la_empresa_seguida_deja_fila_en_follows(quien: Seguidor) -> None:
    empresa_id = crear_empresa("ACME SL")

    add_entry(
        WatchlistEmpresaEntry(
            user_id=quien.user_id, empresa_id=empresa_id, organization_id=quien.organization_id
        )
    )
    # `target_id` es texto aunque la empresa sea un entero: el objetivo es polimórfico.
    assert _seguidos(quien, target_type="empresa") == [("empresa", str(empresa_id))]

    remove_entry(quien.user_id, empresa_id, quien.organization_id)
    assert _seguidos(quien, target_type="empresa") == []


def test_el_descarte_del_radar_deja_fila_con_signo_negativo(quien: Seguidor) -> None:
    sembrar_licitacion("LIC-DESC", "Expediente")

    radar_dismissals.add(
        "LIC-DESC",
        organization_id=quien.organization_id,
        user_id=quien.user_id,
        score=70,
        banda="alta",
    )
    assert _seguidos(quien) == []
    assert _seguidos(quien, kind="descartar") == [("licitacion", "LIC-DESC")]

    radar_dismissals.remove("LIC-DESC", user_id=quien.user_id)
    assert _seguidos(quien, kind="descartar") == []


def test_si_follows_falla_el_favorito_se_guarda_igual(db: ModuleType, quien: Seguidor) -> None:
    """Mientras `follows` sea una copia, la prioridad es el dato del usuario."""
    sembrar_licitacion("LIC-RESIL", "Expediente")

    with patch("db.repositories.follows.connect", side_effect=RuntimeError("follows caída")):
        item = WatchlistRepository().add_item(
            quien.user_id, "LIC-RESIL", quien.organization_id, "private"
        )

    assert item["id_externo"] == "LIC-RESIL"
    with db.connect_read() as c:
        assert c.execute("SELECT COUNT(*) FROM follows").fetchone()[0] == 0


def test_seguir_un_organo_y_un_cpv(quien: Seguidor) -> None:
    objetivos = {("organo", "E05068001"), ("cpv", "72000000")}
    for tipo, objetivo in objetivos:
        _registrar(quien, tipo, objetivo)
    assert set(_seguidos(quien)) == objetivos


def test_quien_sigue_esto(quien: Seguidor) -> None:
    """ADR-031 §D. Cruza organizaciones a propósito: el despachador corre fuera
    de una petición y tiene que avisar a todo el mundo, no a un tenant."""
    otro = crear_seguidor("otro@example.test")
    for seguidor in (quien, otro):
        _registrar(seguidor, "organo", "E05068001")

    seguidores = repo.seguidores("organo", "E05068001")
    assert {(s["user_key"], s["organization_id"]) for s in seguidores} == {
        (quien.user_key, quien.organization_id),
        (otro.user_key, otro.organization_id),
    }


def test_el_script_de_paridad_da_cero_con_la_escritura_doble(quien: Seguidor) -> None:
    """Fija que el script proyecte cada tabla igual que la escritura doble."""
    sembrar_licitacion("LIC-PAR", "Expediente")
    WatchlistRepository().add_item(quien.user_id, "LIC-PAR", quien.organization_id, "private")

    diferencias = {d.tabla: d for d in medir()}
    favoritos = diferencias["watchlist_items"]
    assert (favoritos.filas_origen, favoritos.faltan, favoritos.sobran) == (1, 0, 0)
    assert all(d.ok for d in diferencias.values())


def test_la_paridad_detecta_una_fila_sin_reflejar(quien: Seguidor) -> None:
    favorito_sin_reflejar(quien, "LIC-HUECO")

    favoritos = {d.tabla: d for d in medir()}["watchlist_items"]
    assert (favoritos.faltan, favoritos.ok) == (1, False)
    assert favoritos.ejemplos_faltan == [f"{quien.user_key}→LIC-HUECO"]


def test_seguir_y_dejar_de_seguir_por_follows_llega_al_origen(quien: Seguidor) -> None:
    """Si no, lo que ve el usuario dependería de cuál de las dos tablas se lea."""
    otra = int(OrganizationRepository().create_organization("Otra", quien.user_id)["id"])
    sembrar_licitacion("LIC-ORIGEN", "Expediente")
    favoritos = WatchlistRepository()
    favoritos.add_item(quien.user_id, "LIC-ORIGEN", quien.organization_id, "private")

    _registrar(
        quien._replace(organization_id=otra), "licitacion", "LIC-ORIGEN", visibility="organization"
    )
    (movido,) = favoritos.list_items(quien.user_id, otra)
    assert movido["visibility"] == "organization"
    assert favoritos.list_items(quien.user_id, quien.organization_id) == []
    assert _cuadran()

    assert repo.olvidar(user_id=quien.user_id, target_type="licitacion", target_id="LIC-ORIGEN")
    assert favoritos.list_items(quien.user_id, otra) == []


def test_reclamar_un_favorito_antiguo_reclama_tambien_su_copia(
    db: ModuleType, quien: Seguidor
) -> None:
    """Los de antes de las organizaciones no la llevan, y la paridad los vería distintos siempre."""
    sembrar_licitacion("LIC-ANTIGUA", "Expediente")
    WatchlistRepository().add_item(quien.user_id, "LIC-ANTIGUA", quien.organization_id, "private")
    with db.connect() as c:
        c.execute("UPDATE watchlist_items SET organization_id = NULL")
        c.execute("UPDATE follows SET organization_id = NULL")

    OrganizationRepository().claim_legacy_rows(quien.user_id)

    filas, _total = repo.listar_con_total(user_id=quien.user_id)
    assert [f["organization_id"] for f in filas] == [quien.organization_id]
    assert _cuadran()


def test_dejar_de_seguir_lo_que_solo_estaba_en_el_origen_cuenta(quien: Seguidor) -> None:
    """Si no, la ruta borraba el favorito y contestaba «No seguías eso»."""
    favorito_sin_reflejar(quien, "LIC-SOLO")

    assert repo.olvidar(user_id=quien.user_id, target_type="licitacion", target_id="LIC-SOLO")
    assert WatchlistRepository().list_items(quien.user_id, quien.organization_id) == []


def test_quitarlo_desde_otra_organizacion_no_lo_borra(quien: Seguidor) -> None:
    otra = int(OrganizationRepository().create_organization("Otra", quien.user_id)["id"])
    sembrar_licitacion("LIC-OTRA", "Expediente")
    empresa_id = crear_empresa("Empresa")
    favoritos = WatchlistRepository()
    favoritos.add_item(quien.user_id, "LIC-OTRA", quien.organization_id, "private")
    add_entry(WatchlistEmpresaEntry(quien.user_id, empresa_id, quien.organization_id))

    assert favoritos.remove_item(quien.user_id, "LIC-OTRA", otra) is False
    assert remove_entry(quien.user_id, empresa_id, otra) is False
    assert _cuadran()


def test_un_descarte_caducado_deja_de_contar_sin_borrarse(quien: Seguidor) -> None:
    _registrar(quien, "licitacion", "LIC-VENCIDO", kind="descartar", hasta=iso(-1))

    assert _seguidos(quien, kind="descartar") == []
    assert repo.seguidores("licitacion", "LIC-VENCIDO", kind="descartar") == []
    # La fila sigue ahí: hace falta para poder decir «lo descartaste el día X».
    assert _seguidos(quien, kind="descartar", vigentes=False) == [("licitacion", "LIC-VENCIDO")]


def _seguir_por_api(client: Any, auth: dict[str, str], **campos: Any) -> Any:
    return client.post(
        "/api/v1/follows",
        headers=auth,
        json={"target_type": "cpv", "target_id": "72", "kind": "descartar", **campos},
    )


@pytest.mark.parametrize(
    ("enviado", "guardado"),
    [
        ("2026-12-27", "2026-12-27T00:00:00Z"),
        ("20261227", "2026-12-27T00:00:00Z"),  # básico, no segundos desde 1970
        ("2026-12-27T10:00:00", "2026-12-27T10:00:00Z"),
        ("2026-12-27 10:00:00+00", "2026-12-27T10:00:00Z"),
        ("2026-12-27T10:00:00+02:00", "2026-12-27T08:00:00Z"),
        ("2026-12-27T10:00:00+23:00", "2026-12-26T11:00:00Z"),  # Postgres no admite ese desfase
    ],
)
def test_la_caducidad_admite_iso_8601(
    client: Any, auth: dict[str, str], enviado: str, guardado: str
) -> None:
    respuesta = _seguir_por_api(client, auth, hasta=enviado)
    assert respuesta.status_code == 201, respuesta.text
    assert respuesta.json()["hasta"] == guardado


@pytest.mark.parametrize(
    "hasta",
    ["", "mañana", "1", "infinity", "0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-10:00"],
)
def test_una_caducidad_que_no_es_fecha_es_un_422(
    client: Any, auth: dict[str, str], hasta: str
) -> None:
    """Como 503 («no se pudo guardar») invitaba a reintentar."""
    respuesta = _seguir_por_api(client, auth, hasta=hasta)
    assert respuesta.status_code == 422
    assert "hasta" in respuesta.text


@pytest.mark.parametrize("tipo", ["cpv", "licitacion"])
def test_un_objetivo_con_byte_nulo_es_un_422(client: Any, auth: dict[str, str], tipo: str) -> None:
    respuesta = client.post(
        "/api/v1/follows", headers=auth, json={"target_type": tipo, "target_id": "a\x00b"}
    )
    assert respuesta.status_code == 422


def test_seguir_sigue_ignorando_la_caducidad(client: Any, auth: dict[str, str]) -> None:
    respuesta = _seguir_por_api(client, auth, hasta="", kind="seguir")
    assert respuesta.status_code == 201
    assert respuesta.json()["hasta"] is None
