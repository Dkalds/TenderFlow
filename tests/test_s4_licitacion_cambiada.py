"""Alertas de cambio en expedientes seguidos (S4.5), contra Postgres.

Los tres cortes que definen «avisar bien»: seguido → aviso con campo y valores;
no seguido → nada; re-ingesta sin cambio real → nada.
"""

from __future__ import annotations

import json
from typing import NamedTuple

import pytest
import structlog
from structlog.testing import capture_logs

from db.database import connect
from db.events import count_pending_events, pending_events
from db.repositories.resultados import ResultadoSinAdjudicar, reemplazar_de_expedientes
from scheduler.jobs import event_dispatch
from services import contract_events
from services.contract_events import derive_new_events
from services.novedades import _novedades_de_ficha
from shared.events import CATALOGO
from shared.identity import user_key_from_email
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_miembro, crear_organizacion

_ID = "S4-CAMBIO-1"
_ID_NO_SEGUIDO = "S4-CAMBIO-SIN-SEGUIDOR"


class Seguidora(NamedTuple):
    email: str
    user_id: int
    organization_id: int

    def seguir(
        self, id_externo: str = _ID, *, user_key: str | None = None, visibility: str = "private"
    ) -> None:
        """Favorito anterior al backfill: solo con la clave que da el correo, sin
        ``user_id``. La consulta de seguidores tiene que resolverlo al id
        (``clave_legada_de_usuario``, v181)."""
        insertar(
            "watchlist_items",
            user_key=user_key or user_key_from_email(self.email, 0),
            id_externo=id_externo,
            created_at="2026-09-01",
            organization_id=self.organization_id,
            visibility=visibility,
        )

    def abrir_oportunidad(
        self, id_externo: str = _ID, *, status: str = "identified", con_responsable: bool = True
    ) -> None:
        insertar(
            "pursuits",
            organization_id=self.organization_id,
            licitacion_id=id_externo,
            responsible_user_id=self.user_id if con_responsable else None,
            status=status,
            created_at="2026-09-01",
            updated_at="2026-09-01",
            version=1,
        )

    @property
    def como_seguidor(self) -> dict[str, int]:
        return {"organization_id": self.organization_id, "user_id": self.user_id}


def _alta(email: str) -> Seguidora:
    equipo = crear_organizacion(f"equipo-de-{email.partition('@')[0]}")
    return Seguidora(email, crear_miembro(equipo, email), equipo)


def _lic(id_externo: str) -> None:
    sembrar_licitacion(id_externo, "Expediente", estado="PUB", fecha_limite="2026-12-01")


def _historial(id_externo: str = _ID, **antes: object) -> None:
    """La fila que el upsert habría dejado al cambiar los campos de ``antes``;
    por defecto, el plazo."""
    antes = antes or {"fecha_limite": "2026-11-01"}
    insertar(
        "licitaciones_history",
        id_externo=id_externo,
        captured_at="2026-09-05T10:00:00+00:00",
        snapshot_json=json.dumps(antes),
        changed_fields=",".join(antes),
    )


@pytest.fixture()
def ana(db) -> Seguidora:
    _lic(_ID)
    _lic(_ID_NO_SEGUIDO)
    return _alta("s4-seguidor@example.test")


def _eventos_de_cambio() -> list[dict[str, object]]:
    return [e for e in pending_events() if e["event_type"] == "licitacion.cambiada"]


def test_un_cambio_de_plazo_en_expediente_seguido_avisa_una_vez(ana):
    ana.seguir()
    _historial()

    derive_new_events()

    [evento] = _eventos_de_cambio()
    payload = evento["payload"]
    assert payload["id_externo"] == _ID
    assert payload["changed_fields"] == ["fecha_limite"]
    assert payload["valores"]["fecha_limite"] == {"antes": "2026-11-01", "despues": "2026-12-01"}
    assert payload["seguidores"] == [ana.como_seguidor]

    # El cursor evita releer el historial: otra pasada no repite el aviso.
    pendientes = count_pending_events()
    derive_new_events()
    assert count_pending_events() == pendientes


@pytest.mark.parametrize(
    ("sistema", "desierto", "titulo"),
    [
        ("sda", False, "Ya hay empresas admitidas"),
        ("sda", True, "Ya hay empresas admitidas"),
        ("marco", False, "Expediente adjudicado"),
        ("marco", True, "Declarado desierto"),
    ],
)
def test_un_sda_vivo_no_se_avisa_como_adjudicado_ni_desierto(ana, sistema, desierto, titulo):
    """Se publica adjudicado al admitir a las primeras empresas, y se sigue pudiendo entrar."""
    sembrar_licitacion(
        "S4-SDA",
        "Sistema de software",
        estado="ADJ",
        sistema_contratacion=sistema,
        fecha_limite="2026-10-01",
        fecha_fin="2099-12-31",
    )
    if desierto:
        reemplazar_de_expedientes({"S4-SDA": [ResultadoSinAdjudicar("S4-SDA", "desierto")]})
    ana.seguir("S4-SDA")
    _historial("S4-SDA", estado="PUB")

    derive_new_events()

    [evento] = _eventos_de_cambio()
    [novedad] = _novedades_de_ficha("S4-SDA", desde_iso="2026-09-01", limit=5)
    assert (evento["payload"]["aviso_titulo"], novedad.titulo) == (titulo, titulo)


def test_el_que_queda_desierto_se_avisa_como_desierto_y_no_como_formalizado(ana):
    """PLACSP lo da por resuelto, igual que a los adjudicados: lo que cambia es el resultado."""
    desierta = "S4-DESIERTA"
    sembrar_licitacion(desierta, "Expediente", estado="RES")
    resultado = ResultadoSinAdjudicar(desierta, "desierto", "", None, "2026-11-20", 0)
    reemplazar_de_expedientes({desierta: [resultado]})
    ana.seguir(desierta)
    _historial(desierta, estado="EV")

    derive_new_events()

    [evento] = _eventos_de_cambio()
    assert (evento["payload"]["subtipo"], evento["payload"]["aviso_titulo"]) == (
        "desierto",
        "Declarado desierto",
    )
    with connect() as c:
        linea = c.execute(
            "SELECT tipo, detalle FROM contrato_eventos WHERE licitacion_id = %s", (desierta,)
        ).fetchall()
    assert [tuple(fila) for fila in linea] == [("cambio_estado", "Declarado desierto")]


def test_el_desierto_se_cuenta_una_vez_y_en_el_cambio_que_lo_cierra(ana):
    """Cuatro cambios en la misma pasada, y el resultado que consta hoy es el del cierre."""
    desierta = "S4-DESIERTA"
    sembrar_licitacion(desierta, "Expediente", estado="PUB")
    reemplazar_de_expedientes({desierta: [ResultadoSinAdjudicar(desierta, "desierto")]})
    ana.seguir(desierta)
    for estado in ("PUB", "EV", "ADJ", "RES"):
        _historial(desierta, estado=estado)

    derive_new_events()

    avisos = [(e["payload"]["valores"]["estado"], e["payload"]) for e in _eventos_de_cambio()]
    assert [(estado["despues"], p["subtipo"] == "desierto") for estado, p in avisos] == [
        ("EV", False),
        ("ADJ", True),
        ("RES", False),
        ("PUB", False),
    ]
    with connect() as c:
        linea = c.execute(
            "SELECT tipo, detalle FROM contrato_eventos WHERE licitacion_id = %s "
            "ORDER BY history_id",
            (desierta,),
        ).fetchall()
    assert [tuple(f) for f in linea] == [
        ("cambio_estado", "estado PUB → EV"),
        ("cambio_estado", "Declarado desierto"),
        ("cambio_estado", "estado ADJ → RES"),
        ("cambio_estado", "estado RES → PUB"),
    ]


@pytest.mark.parametrize("borde", ["9999-12-31T23:30:00+00:00", "0001-01-01T00:30:00+02:00"])
def test_un_plazo_en_el_borde_del_calendario_no_calla_a_los_demas_expedientes(ana, borde):
    """Cada uno recibe su aviso y la cola avanza."""
    bea = _alta("s4-seguidor-borde@example.test")
    sembrar_licitacion("S4-BORDE", "Expediente", estado="PUB", fecha_limite=borde)
    ana.seguir("S4-BORDE")
    bea.seguir()
    _historial("S4-BORDE", fecha_limite="2026-11-01T10:00:00+00:00")
    _historial()

    derive_new_events()

    avisos = {e["payload"]["id_externo"]: e["payload"] for e in _eventos_de_cambio()}
    assert avisos.keys() == {"S4-BORDE", _ID}
    assert avisos["S4-BORDE"]["valores"]["fecha_limite"]["despues"] == borde
    assert avisos[_ID]["seguidores"] == [bea.como_seguidor]


def test_el_despachador_escribe_la_alerta_in_app_con_campo_y_valores(ana, db):
    """Criterio de S4.5: el seguidor ve QUÉ cambió y a QUÉ, no un «algo cambió»."""
    ana.seguir()
    _historial()
    derive_new_events()
    event_dispatch.dispatch_pending()

    with db.connect() as c:
        [(licitacion_id, body)] = c.execute(
            "SELECT licitacion_id, body FROM user_notifications "
            "WHERE user_id = %s AND organization_id = %s",
            (ana.user_id, ana.organization_id),
        ).fetchall()
    assert licitacion_id == _ID
    assert "fecha_limite" in body
    assert "2026-11-01" in body
    assert "2026-12-01" in body


def test_dos_organizaciones_que_siguen_el_expediente_reciben_cada_una_su_evento(ana):
    """Un evento sin dueño con los seguidores de todas hacía que el webhook de
    una organización recibiera quién seguía el expediente en las demás."""
    bea = _alta("s4-seguidor-b@example.test")
    ana.seguir()
    bea.seguir()
    _historial()

    derive_new_events()

    eventos = _eventos_de_cambio()
    assert len(eventos) == 2
    assert {e["organization_id"]: e["payload"]["seguidores"] for e in eventos} == {
        s.organization_id: [s.como_seguidor] for s in (ana, bea)
    }


@pytest.mark.parametrize(
    "baja",
    [
        "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s",
        "DELETE FROM organization_memberships WHERE user_id = %s",
        "UPDATE users SET deactivated_at = now()::text WHERE id = %s",
    ],
    ids=["revocada", "sin-membresia", "cuenta-cerrada"],
)
def test_el_favorito_de_quien_ya_no_esta_en_el_equipo_no_cuenta_como_seguimiento(ana, db, baja):
    """Nadie del equipo lo sigue ya: su webhook tampoco tiene que recibir el cambio."""
    ana.seguir()
    _historial()
    with db.connect() as c:
        c.execute(baja, (ana.user_id,))

    derive_new_events()

    assert _eventos_de_cambio() == []


@pytest.mark.parametrize(
    ("caso", "sale_al_equipo"),
    [
        ("privado", False),
        ("privado y oportunidad cerrada", False),
        ("compartido", True),
        ("privado y otro compartido", True),
        ("privado y oportunidad abierta", True),
        ("privado y oportunidad sin responsable", True),
    ],
)
def test_lo_que_solo_se_sigue_en_privado_no_sale_al_equipo(ana, caso, sale_al_equipo):
    """A quien lo sigue le llega siempre a su campana; el webhook es de toda la organización."""
    ana.seguir(visibility="organization" if caso == "compartido" else "private")
    if "otro" in caso:
        bea = crear_miembro(ana.organization_id, "s4-companera@example.test")
        Seguidora("s4-companera@example.test", bea, ana.organization_id).seguir(
            visibility="organization"
        )
    if "oportunidad" in caso:
        ana.abrir_oportunidad(
            status="lost" if "cerrada" in caso else "identified",
            con_responsable="sin responsable" not in caso,
        )
    _historial()

    derive_new_events()

    [evento] = _eventos_de_cambio()
    spec = CATALOGO["licitacion.cambiada"]
    assert event_dispatch._sale_al_equipo(evento, spec) is sale_al_equipo
    assert ana.como_seguidor in evento["payload"]["seguidores"]


def test_los_seguidores_del_lote_salen_de_una_sola_consulta(ana, monkeypatch):
    """Uno sigue como favorito, otro como oportunidad: cada evento lleva los
    suyos, y la base se consulta una vez y solo por lo que cambió de verdad."""
    en_pursuit = "S4-CAMBIO-PURSUIT"
    sin_cambio_real = "S4-CAMBIO-IGUAL"
    _lic(en_pursuit)
    _lic(sin_cambio_real)
    ana.seguir()
    ana.seguir(sin_cambio_real)
    ana.abrir_oportunidad(en_pursuit)
    for id_externo in (_ID, _ID_NO_SEGUIDO, en_pursuit):
        _historial(id_externo)
    _historial(sin_cambio_real, fecha_limite="2026-12-01")

    consultas: list[set[str]] = []
    real = contract_events.seguidores_de_licitaciones
    monkeypatch.setattr(
        contract_events,
        "seguidores_de_licitaciones",
        lambda ids: consultas.append(set(ids)) or real(ids),
    )

    derive_new_events()

    assert consultas == [{_ID, _ID_NO_SEGUIDO, en_pursuit}]
    assert {e["aggregate_id"]: e["payload"]["seguidores"] for e in _eventos_de_cambio()} == {
        _ID: [ana.como_seguidor],
        en_pursuit: [ana.como_seguidor],
    }


def test_una_reingesta_no_retrasa_el_aviso_que_llega_detras(ana):
    """Una llamada vacía la cola aunque ocupe varios lotes."""
    ana.seguir()
    for _ in range(3):
        _historial(_ID_NO_SEGUIDO, descripcion=None)
    _historial()

    derive_new_events(batch_size=1)

    assert [e["aggregate_id"] for e in _eventos_de_cambio()] == [_ID]


def test_un_lote_lleno_deja_en_el_log_lo_que_queda_pendiente(ana, monkeypatch):
    """Sin presupuesto se procesa un solo lote: el resto espera a la llamada
    siguiente y tiene que verse cuánto es."""
    # El del módulo puede venir atado a la configuración de otro test, y ese
    # `capture_logs` no lo ve.
    monkeypatch.setattr("services.contract_events.log", structlog.get_logger())
    for _ in range(3):
        _historial()

    def _pendientes(batch_size: int) -> list[int]:
        with capture_logs() as logs:
            derive_new_events(batch_size=batch_size, presupuesto_s=0)
        return [e["pendientes"] for e in logs if e["event"] == "contract_events_pendientes"]

    assert _pendientes(1) == [2]
    # El lote que se llena justo con lo último no avisa: no queda nada.
    assert _pendientes(2) == []
    assert _pendientes(2) == []


@pytest.mark.parametrize(
    ("clave", "id_externo", "antes"),
    [
        (None, _ID_NO_SEGUIDO, {"fecha_limite": "2026-11-01"}),
        # Sin usuario detrás de la clave no hay bandeja que lea el aviso.
        ("uk-huerfana", _ID, {"fecha_limite": "2026-11-01"}),
        # ``values_equal``: el historial dice que cambió, pero el valor es el mismo.
        (None, _ID, {"fecha_limite": "2026-12-01"}),
        # Un retoque de redacción no es una novedad del expediente.
        (None, _ID, {"titulo": "Título anterior"}),
    ],
    ids=["no seguido", "clave de nadie", "mismo valor", "redacción"],
)
def test_lo_que_no_despierta_a_nadie(ana, clave, id_externo, antes):
    ana.seguir(user_key=clave)
    _historial(id_externo, **antes)

    derive_new_events()

    assert _eventos_de_cambio() == []


@pytest.mark.parametrize(("status", "avisa"), [("identified", True), ("lost", False)])
def test_una_oportunidad_cuenta_como_seguimiento_mientras_esta_viva(ana, status, avisa):
    """No hace falta tener el expediente en favoritos: si es una oportunidad
    viva de la organización, su responsable quiere enterarse."""
    ana.abrir_oportunidad(status=status)
    _historial(estado="EV")

    derive_new_events()

    seguidores = [e["payload"]["seguidores"] for e in _eventos_de_cambio()]
    assert seguidores == ([[ana.como_seguidor]] if avisa else [])
