"""``GET /api/v1/analytics/resumen/novedades`` — la última visita de verdad.

Lee la misma marca que ``/resumen/desde-mi-ultima-visita``
(``notification_reads``, con el mismo tope de días). Sin ningún mock: contra
``users.last_login``, que ninguna migración crea, los dobles daban verde y la
pantalla decía «Todo al día» siempre.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from services.novedades import DIAS_MAXIMOS
from shared.identity import user_key_from_email
from tests.analitica_comun import iso
from tests.claves import clave_de_prueba
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario

_URL = "/api/v1/analytics/resumen/novedades"
_URL_BANDA = "/api/v1/analytics/resumen/desde-mi-ultima-visita"


@pytest.fixture()
def visitante(client):
    """Da de alta a un usuario con API key; ``visita`` es una lectura de la campana,
    que es lo que la ruta toma como última visita."""

    def _crear(nombre: str, visita: str | None = None) -> dict[str, str]:
        email = f"{nombre}@example.test"
        user_id = crear_usuario(email)
        if visita:
            with connect() as c:
                c.execute(
                    "INSERT INTO notification_reads (user_key, notification_id, read_at) "
                    "VALUES (%s, 'leida', %s)",
                    (user_key_from_email(email, user_id), visita),
                )
        return {"X-API-Key": clave_de_prueba(nombre, scopes="*", user_id=user_id)}

    return _crear


@pytest.fixture()
def novedades(client):
    def _pedir(cabeceras: dict[str, str], **ambito: str) -> tuple[set[str], dict[str, Any]]:
        """``(ids de la muestra, cuerpo)``."""
        respuesta = client.get(_URL, params=ambito, headers=cabeceras)
        assert respuesta.status_code == 200
        cuerpo = respuesta.json()
        ids = {fila["id_externo"] for fila in cuerpo["sample"]}
        assert cuerpo["count"] == len(ids)
        return ids, cuerpo

    return _pedir


def _publicada(id_externo: str, hace_dias: float, **campos: Any) -> None:
    fecha = iso(-hace_dias)
    sembrar_licitacion(
        id_externo,
        "Expediente",
        **{
            "estado": "PUB",
            "fecha_publicacion": fecha,
            "fecha_extraccion": fecha,
            "ccaa": "Madrid",
            **campos,
        },
    )


def test_sin_credenciales_no_hay_novedades(client):
    assert client.get(_URL).status_code == 401


def test_cuenta_lo_publicado_desde_la_ultima_visita(visitante, novedades):
    _publicada("NOV-NUEVA", 1)
    _publicada("NOV-VIEJA", 5)
    visita = iso(-3)

    ids, cuerpo = novedades(visitante("nov-cuenta", visita))

    assert ids == {"NOV-NUEVA"}
    assert cuerpo["desde"] == visita


@pytest.mark.parametrize("hace_dias", [2, DIAS_MAXIMOS + 30], ids=["reciente", "pasado_el_tope"])
def test_el_corte_es_el_de_la_banda_de_arriba(client, visitante, novedades, hace_dias):
    """Con dos cortes distintos la pantalla afirmaba dos últimas visitas a la vez."""
    cabeceras = visitante("nov-corte", iso(-hace_dias))

    _, cuerpo = novedades(cabeceras)
    banda = client.get(_URL_BANDA, headers=cabeceras).json()

    assert cuerpo["desde"][:16] == banda["desde"][:16]


def test_sin_ultima_visita_mira_el_tope_en_vez_de_decir_todo_al_dia(visitante, novedades):
    """Quien no tiene marca no está «al día»: se le cuenta la ventana máxima."""
    _publicada("NOV-DENTRO", 2)
    _publicada("NOV-FUERA", DIAS_MAXIMOS + 6)

    ids, cuerpo = novedades(visitante("nov-primera"))

    assert ids == {"NOV-DENTRO"}
    esperado = datetime.now(UTC) - timedelta(days=DIAS_MAXIMOS)
    assert abs(datetime.fromisoformat(cuerpo["desde"]) - esperado) < timedelta(minutes=5)


def test_marcar_todo_como_visto_mueve_el_corte(client, visitante, novedades):
    cabeceras = visitante("nov-visto", iso(-1))
    _publicada("NOV-HOY", 0.05)
    assert novedades(cabeceras)[0] == {"NOV-HOY"}

    assert client.post(f"{_URL_BANDA}/visto", headers=cabeceras).status_code == 200

    ids, cuerpo = novedades(cabeceras)
    assert ids == set()
    assert datetime.fromisoformat(cuerpo["desde"]) > datetime.now(UTC) - timedelta(minutes=5)


def test_la_marca_de_otro_usuario_no_cuenta(visitante, novedades):
    """Ana ya lo vio todo; Bea no. El corte es por principal."""
    _publicada("NOV-COMPARTIDA", 0.25)

    assert novedades(visitante("nov-ana", iso(-0.05)))[0] == set()
    assert novedades(visitante("nov-bea"))[0] == {"NOV-COMPARTIDA"}


def test_cuenta_dentro_del_ambito(visitante, novedades):
    """Es la cifra de nuevas del Resumen: mide el ámbito de la barra."""
    cabeceras = visitante("nov-ambito", iso(-1))
    _publicada("NOV-MADRID", 0.25)
    _publicada("NOV-CATALUNA", 0.25, ccaa="Cataluña")

    assert novedades(cabeceras)[0] == {"NOV-MADRID", "NOV-CATALUNA"}
    assert novedades(cabeceras, ccaa="Madrid")[0] == {"NOV-MADRID"}


def test_sin_hora_cuenta_desde_el_dia_siguiente_al_corte(visitante, novedades):
    """Así llega la fecha de publicación, y desde ese día enlaza la web las nuevas
    (``puertaLicitaciones``): si aquí contara el del corte, abriría menos de las que dice."""
    visita = iso(-3)
    corte = date.fromisoformat(visita[:10])
    for dias in (-1, 0, 1, 2):
        publicada = (corte + timedelta(days=dias)).isoformat()
        _publicada(f"NOV-{dias}", 0, fecha_publicacion=publicada)

    assert novedades(visitante("nov-dia", visita))[0] == {"NOV-1", "NOV-2"}


def test_en_plazo_son_parte_de_las_que_cuenta_el_calendario(client, visitante, novedades):
    """El Resumen las dice juntas: «30 en plazo, 2 nuevas»."""
    from shared.dates import hoy_peninsular

    hoy = hoy_peninsular()
    cabeceras = visitante("nov-plazo", iso(-1))
    _publicada("NOV-HOY", 0.25, fecha_limite=hoy.isoformat())
    _publicada("NOV-LEJOS", 0.25)
    _publicada("NOV-VENCIDA", 0.25, fecha_limite=(hoy - timedelta(days=1)).isoformat())
    _publicada("NOV-SIN-PLAZO", 0.25, fecha_limite=None)
    _publicada("NOV-RESUELTA", 0.25, estado="RES")
    # Fuera del universo del producto: el calendario no la cuenta.
    _publicada("NOV-AJENA", 0.25, cpv="45000000", analysis_universe="pscp_observed")

    ids, _ = novedades(cabeceras, solo_abiertas="true", en_plazo="true")
    calendario = client.get(
        "/api/v1/analytics/calendario/vencimientos",
        params={"desde": hoy.isoformat(), "hasta": hoy.isoformat(), "solo_abiertas": "true"},
        headers=cabeceras,
    ).json()

    assert ids == {"NOV-HOY", "NOV-LEJOS"}
    assert calendario["kpis"]["en_plazo"] == len(ids)
