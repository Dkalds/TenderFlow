"""El ámbito de la agenda, ejecutado contra Postgres: pursuits y tareas.

``tests/test_pursuits_agenda.py`` cubre ``ambito_agenda_sql`` como texto; aquí se
comprueba que las dos consultas de la agenda ven **el mismo universo**.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.agenda import signal_rows
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from services.watchlist_rules import WatchlistRule
from shared.dates import hoy_peninsular
from shared.dto import PursuitCreate
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_usuario

_SAP = "LIC-AMB-SAP"
# Lo que de verdad guarda la columna: tiene que salir por SAP y por Salesforce.
_MULTI = "LIC-AMB-MULTI"
_ORACLE = "LIC-AMB-ORACLE"
_SIN_DATO = "LIC-AMB-SIN-DATO"
_CERRADA = "LIC-AMB-CERRADA"

_EXPEDIENTES: dict[str, tuple[str | None, str | None]] = {
    _SAP: ("SAP", "Galicia"),
    _MULTI: ("SAP,Salesforce", "Madrid"),
    _ORACLE: ("Oracle", "Galicia"),
    _SIN_DATO: (None, None),
    _CERRADA: ("SAP", "Galicia"),
}


def test_senales_descartan_cierres_intradia_antes_del_limite(tmp_db: Any) -> None:
    ahora = datetime.now(UTC)
    for nombre, fecha in (
        ("ANTES", (ahora - timedelta(minutes=1)).isoformat()),
        ("DESPUES", (ahora + timedelta(minutes=1)).isoformat()),
        ("SIN-HORA", hoy_peninsular(ahora).isoformat()),
    ):
        sembrar_licitacion(nombre, "Soporte TI", estado="PUB", fecha_limite=fecha)
    filas = signal_rows([], user_id=1, organization_id=1, limit=2)
    assert {fila["id_externo"] for fila in filas} == {"DESPUES", "SIN-HORA"}


@dataclass(frozen=True)
class _Escenario:
    owner: int
    otro: int
    organizacion: int

    def pursuits(self) -> dict[str, dict[str, Any]]:
        filas, _truncado = PursuitRepository().agenda_rows(self.organizacion)
        return {str(f["licitacion_id"]): f for f in filas}

    def tareas(self) -> list[dict[str, Any]]:
        filas, _truncado = PursuitTasksRepository().agenda_rows(self.organizacion)
        return filas


@pytest.fixture()
def escenario(tmp_db: Any) -> _Escenario:
    """Cuatro oportunidades abiertas con una tarea cada una, y una cerrada."""
    from services.pursuits import create_pursuit

    owner = crear_usuario("owner-ambito@example.test")
    otro = crear_usuario("otro-ambito@example.test")
    repo = OrganizationRepository()
    organizacion = int(repo.create_organization("Equipo ámbito", owner)["id"])
    repo.add_membership(organizacion, otro, "member")

    for licitacion_id, (tecnologia, ccaa) in _EXPEDIENTES.items():
        sembrar_licitacion(
            licitacion_id,
            f"Expediente {licitacion_id}",
            tecnologia=tecnologia,
            ccaa=ccaa,
            estado=None,
            url=f"https://example.test/{licitacion_id}",
        )
        creado, _nuevo = create_pursuit(
            owner,
            PursuitCreate(
                licitacion_id=licitacion_id,
                organization_id=organizacion,
                responsible_user_id=otro if licitacion_id == _ORACLE else owner,
            ),
        )
        PursuitTasksRepository().create(
            pursuit_id=int(creado.id),
            organization_id=organizacion,
            titulo=f"Preparar {licitacion_id}",
            vence="2026-10-01",
        )

    with connect() as conn:
        conn.execute("UPDATE pursuits SET status = 'lost' WHERE licitacion_id = %s", (_CERRADA,))
    return _Escenario(owner, otro, organizacion)


# ── El mismo universo para oportunidades y tareas ─────────────────────────


@pytest.fixture(params=["pursuits", "tareas"])
def consulta(request: pytest.FixtureRequest, escenario: _Escenario) -> Callable[..., set[str]]:
    """Los expedientes que devuelve cada una de las dos consultas de la agenda."""
    repo: Any = PursuitRepository() if request.param == "pursuits" else PursuitTasksRepository()

    def _ids(**ambito: Any) -> set[str]:
        filas, _truncado = repo.agenda_rows(escenario.organizacion, **ambito)
        ids = [str(fila["licitacion_id"]) for fila in filas]
        assert len(ids) == len(set(ids))
        return set(ids)

    return _ids


@pytest.mark.parametrize(
    ("ambito", "esperados"),
    [
        # La cerrada no: ni ella ni su tarea son trabajo por hacer.
        pytest.param({}, {_SAP, _MULTI, _ORACLE, _SIN_DATO}, id="sin_ambito"),
        # Con un filtro, quien no declara el dato queda fuera: no se afirma que lo cumpla.
        pytest.param({"tecnologias": ["SAP"]}, {_SAP, _MULTI}, id="sap_y_multi"),
        pytest.param({"tecnologias": ["Salesforce"]}, {_MULTI}, id="salesforce_en_multi"),
        pytest.param({"tecnologias": ["Oracle", "Salesforce"]}, {_ORACLE, _MULTI}, id="or_tecno"),
        pytest.param({"ccaas": ["Galicia"]}, {_SAP, _ORACLE}, id="una_ccaa"),
        pytest.param({"ccaas": ["Galicia", "Madrid"]}, {_SAP, _MULTI, _ORACLE}, id="or_ccaa"),
        pytest.param({"tecnologias": ["SAP"], "ccaas": ["Madrid"]}, {_MULTI}, id="and_entre_ambas"),
    ],
)
def test_el_ambito_filtra_igual_las_dos_consultas(
    consulta: Callable[..., set[str]], ambito: dict[str, list[str]], esperados: set[str]
) -> None:
    assert consulta(**ambito) == esperados


def test_el_responsable_acota_las_dos_consultas(
    consulta: Callable[..., set[str]], escenario: _Escenario
) -> None:
    """«Solo mías» se mide por el responsable de la **oportunidad**."""
    assert consulta(responsible_user_id=escenario.otro) == {_ORACLE}
    assert consulta(responsible_user_id=escenario.owner) == {_SAP, _MULTI, _SIN_DATO}


def test_el_tope_se_declara_en_vez_de_presentarse_como_el_total(escenario: _Escenario) -> None:
    repo: Any = PursuitRepository()
    filas, truncado = repo.agenda_rows(escenario.organizacion, limit=2)
    assert (len(filas), truncado) == (2, True)

    completas, sin_cortar = repo.agenda_rows(escenario.organizacion, limit=50)
    assert (len(completas), sin_cortar) == (4, False)


# ── Lo que sólo mira la consulta de tareas ────────────────────────────────


def test_la_fila_de_una_tarea_trae_los_campos_de_su_oportunidad(escenario: _Escenario) -> None:
    """Con los mismos alias que la de pursuits: el servicio usa un solo constructor."""
    [fila] = [f for f in escenario.tareas() if f["licitacion_id"] == _MULTI]

    assert fila["tarea_texto"] == f"Preparar {_MULTI}"
    assert str(fila["tarea_vence"])[:10] == "2026-10-01"
    assert fila["tarea_estado"] == "pendiente"
    assert fila["titulo"] == f"Expediente {_MULTI}"
    assert fila["organo"] == "Ayuntamiento de Pruebas"
    assert (fila["ccaa"], fila["tecnologia"]) == ("Madrid", "SAP,Salesforce")
    assert fila["importe_eur"] == 250_000.0
    assert fila["url"] == f"https://example.test/{_MULTI}"
    assert int(fila["version"]) >= 1
    assert fila["responsible_user_id"] == escenario.owner


def test_una_tarea_cerrada_o_borrada_sale_y_la_que_no_tiene_fecha_va_al_final(
    escenario: _Escenario,
) -> None:
    repo = PursuitTasksRepository()
    tarea_de = {str(f["licitacion_id"]): int(f["tarea_id"]) for f in escenario.tareas()}

    repo.update(escenario.organizacion, tarea_de[_SAP], limpiar_vence=True)
    ultima = escenario.tareas()[-1]
    assert int(ultima["tarea_id"]) == tarea_de[_SAP]
    assert ultima["tarea_vence"] is None

    repo.update(escenario.organizacion, tarea_de[_SAP], estado="hecha")
    repo.delete(escenario.organizacion, tarea_de[_ORACLE])
    quedan = sorted(str(f["licitacion_id"]) for f in escenario.tareas())
    assert quedan == sorted([_MULTI, _SIN_DATO])


# ── Lo que la fila sabe de su expediente ──────────────────────────────────


def _adjudicar(*adjudicaciones: tuple[str, str | None], importe: float | None = None) -> None:
    """Adjudica ``_SAP`` a cada ``(nombre, lote)``, creando sus lotes."""
    extraccion = "2026-09-20T10:00:00+00:00"
    with connect() as conn:
        ids: dict[str | None, int | None] = {None: None}
        for nombre, lote in adjudicaciones:
            if lote not in ids:
                [ids[lote]] = conn.execute(
                    "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
                    "VALUES (%s, %s, 'Lote', %s) RETURNING id",
                    (_SAP, lote, extraccion),
                ).fetchone()
            conn.execute(
                "INSERT INTO adjudicaciones "
                "(licitacion_id, nombre, lote_id, importe_adjudicado, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, %s)",
                (_SAP, nombre, ids[lote], importe, extraccion),
            )


def _avisos_de_cierre(escenario: _Escenario) -> list[dict[str, Any]]:
    return [
        dict(f)
        for f in PursuitRepository().open_with_award_rows()
        if (f["licitacion_id"], f["organization_id"]) == (_SAP, escenario.organizacion)
    ]


def test_la_fila_trae_el_estado_y_los_adjudicatarios_de_su_expediente(
    escenario: _Escenario,
) -> None:
    """Es lo que saca del tramo «Sin fecha» a una oportunidad ya adjudicada."""
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET estado = 'RES' WHERE id_externo = %s", (_SAP,))
    # Un mismo adjudicatario en dos filas (dos lotes, dos importes) sale una vez.
    _adjudicar(("Indra", None), ("Accenture", None), ("Indra", None))

    filas = escenario.pursuits()

    assert filas[_SAP]["tender_estado"] == "RES"
    assert filas[_SAP]["adjudicatarios"] == "Accenture, Indra"
    # Sin estado y sin adjudicación no se inventa ninguno de los dos.
    assert filas[_MULTI]["tender_estado"] is None
    assert filas[_MULTI]["adjudicatarios"] is None


def test_sin_base_acreditada_la_oportunidad_conserva_el_importe_publicado(
    escenario: _Escenario,
) -> None:
    """Sin saber si lleva IVA no se suma, pero sí se dice: «sin publicar» sería falso."""
    from services.pursuits_agenda_montaje import get_agenda

    agenda = get_agenda(escenario.owner, organization_id=escenario.organizacion)

    importes = {(i.kind, i.importe_eur, i.importe_publicado) for i in agenda.items}
    assert importes == {("pursuit", None, 250_000.0), ("tarea", 250_000.0, None)}


def test_un_importe_cero_es_que_no_se_publico(escenario: _Escenario) -> None:
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET importe = 0 WHERE id_externo = %s", (_SAP,))

    publicados = {i: f["importe_publicado"] for i, f in escenario.pursuits().items()}
    assert (publicados[_SAP], publicados[_MULTI]) == (None, 250_000.0)


@pytest.mark.parametrize(
    ("lote", "adjudicaciones", "adjudicatarios"),
    [
        # Una adjudicación que no dice de qué lote es no se le atribuye a ninguno.
        pytest.param("2", [("Indra", None)], None, id="sin_lote"),
        pytest.param("2", [("Indra", "2")], "Indra", id="la_de_su_lote"),
        pytest.param("2", [("Indra", "1")], None, id="la_de_otro_lote"),
        pytest.param("2", [("Accenture", "1"), ("Indra", "2")], "Indra", id="solo_la_suya"),
        pytest.param(
            None, [("Accenture", "1"), ("Indra", "2")], "Accenture, Indra", id="todo_el_expediente"
        ),
    ],
)
def test_la_agenda_y_el_cierre_asistido_solo_ven_la_adjudicacion_del_lote_perseguido(
    escenario: _Escenario,
    lote: str | None,
    adjudicaciones: list[tuple[str, str | None]],
    adjudicatarios: str | None,
) -> None:
    _adjudicar(*adjudicaciones)
    with connect() as conn:
        conn.execute("UPDATE pursuits SET lote_numero = %s WHERE licitacion_id = %s", (lote, _SAP))

    assert escenario.pursuits()[_SAP]["adjudicatarios"] == adjudicatarios
    assert [f["adjudicatarios"] for f in _avisos_de_cierre(escenario)] == (
        [] if adjudicatarios is None else [adjudicatarios]
    )


@dataclass(frozen=True)
class _Caso:
    """Una oportunidad abierta hoy y la adjudicación que consta de su expediente."""

    vista_hace: int = 1
    adjudicada_hace: int | None = None
    acaba_en: int | None = 150
    lote_adjudicado: str | None = None
    lote_perseguido: str | None = None
    status: str = "identified"


@pytest.mark.parametrize(
    ("caso", "anticipada", "avisos"),
    [
        pytest.param(_Caso(), True, 0, id="ya_adjudicado"),
        pytest.param(_Caso(vista_hace=-1), False, 1, id="se_adjudico_despues"),
        # Enlazarla con su empresa le pone la hora del enlace: la fecha de
        # adjudicación dice que el contrato ya estaba dado.
        pytest.param(_Caso(vista_hace=-1, adjudicada_hace=30), True, 0, id="enlazada_despues"),
        pytest.param(_Caso(vista_hace=-1, adjudicada_hace=0), False, 1, id="adjudicada_ese_dia"),
        pytest.param(_Caso(acaba_en=None), True, 0, id="sin_fecha_de_fin"),
        # Un contrato que ya había terminado no se está anticipando.
        pytest.param(_Caso(acaba_en=-400), False, 1, id="ya_terminado"),
        pytest.param(
            _Caso(lote_adjudicado="1", lote_perseguido="2"), False, 0, id="adjudicado_otro_lote"
        ),
        # Hay una oferta esperando resultado: el aviso es el que lo trae.
        pytest.param(_Caso(status="submitted"), True, 1, id="con_oferta_presentada"),
    ],
)
def test_anticipar_es_abrir_la_oportunidad_con_el_contrato_ya_adjudicado(
    escenario: _Escenario, caso: _Caso, anticipada: bool, avisos: int
) -> None:
    hoy = hoy_peninsular()
    fin = None if caso.acaba_en is None else (hoy + timedelta(days=caso.acaba_en)).isoformat()
    vista = (datetime.now(UTC) - timedelta(days=caso.vista_hace)).isoformat()
    adjudicada = (
        None
        if caso.adjudicada_hace is None
        else (hoy - timedelta(days=caso.adjudicada_hace)).isoformat()
    )
    _adjudicar(("Indra", caso.lote_adjudicado))
    with connect() as conn:
        conn.execute(
            "UPDATE adjudicaciones SET primera_extraccion = %s, fecha_adjudicacion = %s "
            "WHERE licitacion_id = %s",
            (vista, adjudicada, _SAP),
        )
        conn.execute("UPDATE licitaciones SET fecha_fin = %s WHERE id_externo = %s", (fin, _SAP))
        conn.execute(
            "UPDATE pursuits SET lote_numero = %s, status = %s WHERE licitacion_id = %s",
            (caso.lote_perseguido, caso.status, _SAP),
        )

    fila = escenario.pursuits()[_SAP]

    assert fila["anticipada"] is anticipada
    assert (fila["contrato_fin"], fila["contrato_fin_origen"]) == (
        (fin, "real" if fin else "desconocida") if anticipada else (None, None)
    )
    assert len(_avisos_de_cierre(escenario)) == avisos


@pytest.mark.parametrize(
    ("status", "acaba_en", "admite", "avisos"),
    [
        pytest.param("identified", 900, True, 0, id="aun_se_entra"),
        # El aviso sale una vez: con las que ya entraron, se perdería el del resultado propio.
        pytest.param("submitted", 900, True, 0, id="solicitud_presentada"),
        pytest.param("submitted", -1, False, 1, id="acabado"),
    ],
)
def test_de_un_sda_vivo_no_se_avisa_que_ya_esta_adjudicado(
    escenario: _Escenario, status: str, acaba_en: int, admite: bool, avisos: int
) -> None:
    _adjudicar(("Indra", None))
    fin = (hoy_peninsular() + timedelta(days=acaba_en)).isoformat()
    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET sistema_contratacion = 'sda', estado = 'ADJ', fecha_fin = %s "
            "WHERE id_externo = %s",
            (fin, _SAP),
        )
        conn.execute("UPDATE pursuits SET status = %s WHERE licitacion_id = %s", (status, _SAP))

    assert escenario.pursuits()[_SAP]["admite_empresas"] is admite
    assert len(_avisos_de_cierre(escenario)) == avisos


def test_el_importe_del_aviso_no_suma_una_ute_por_miembro(escenario: _Escenario) -> None:
    """La fuente repite el importe íntegro en la fila de cada miembro de la UTE."""
    _adjudicar(("Accenture", "1"), ("Socia SA", "1"), ("Indra", "2"), importe=100_000)

    [aviso] = _avisos_de_cierre(escenario)

    assert aviso["importe_total"] == 200_000.0


def test_la_agenda_lee_lo_propio_con_una_sola_conexion(
    escenario: _Escenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cada lectura suelta con ámbito cuesta tres viajes a la base: van agrupadas."""
    import db.connection as conn_mod
    from services.pursuits_agenda_montaje import get_agenda

    pedidas: list[bool] = []
    get_conn = conn_mod._get_conn

    def _contar(*args: Any, **kwargs: Any) -> Any:
        pedidas.append(bool(kwargs.get("read_only")))
        return get_conn(*args, **kwargs)

    monkeypatch.setattr(conn_mod, "_get_conn", _contar)
    respuesta = get_agenda(escenario.owner, organization_id=escenario.organizacion)

    assert respuesta.reglas_activas == 0
    # La membresía, que va antes de abrir el ámbito, y el grupo.
    assert pedidas == [True, True]


# ── Señales: la regla entera, no solo keyword/CPV/importe/CCAA ────────────


@pytest.mark.parametrize(
    ("regla", "esperadas"),
    [
        # La alerta por defecto: solo tecnología. Listaba todo el corpus.
        pytest.param({"tecnologia": "Oracle"}, {"SEN-ORA"}, id="tecnologia"),
        pytest.param({"keyword": "s/4hana"}, {"SEN-SAP"}, id="keyword_sin_caja"),
        pytest.param({"organo": "Xunta de Galicia"}, {"SEN-ORA"}, id="organo"),
        pytest.param({"plazo_min_dias": 10}, {"SEN-ORA"}, id="plazo_min"),
        pytest.param({"tecnologia": "SAP"}, {"SEN-SAP", "SEN-ORA"}, id="csv"),
    ],
)
def test_la_senal_aplica_todos_los_criterios_de_la_regla(
    tmp_db: Any, regla: dict[str, Any], esperadas: set[str]
) -> None:
    """Mismo predicado que la vista previa y las alertas de la regla."""
    from services.pursuits_agenda_montaje import _agenda_senales

    hoy = hoy_peninsular()
    for id_externo, titulo, organo, tecnologia, dias in (
        ("SEN-SAP", "Soporte SAP S/4HANA", "Ayuntamiento de Vigo", "SAP", 3),
        ("SEN-ORA", "Licencias Oracle", "Xunta de Galicia", "Oracle,SAP", 20),
    ):
        sembrar_licitacion(
            id_externo,
            titulo,
            organo_contratacion=organo,
            tecnologia=tecnologia,
            estado="PUB",
            fecha_limite=(hoy + timedelta(days=dias)).isoformat(),
        )

    senales, _truncadas = _agenda_senales(
        [WatchlistRule(id=1, **regla)], 1, 1, hoy, tecnologias=[], ccaas=[]
    )

    assert {str(s.licitacion_id) for s in senales} == esperadas
