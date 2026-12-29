"""El ámbito de la agenda, ejecutado contra Postgres: pursuits y tareas.

La barra de ámbito de «Mi Pipeline» manda **varios** valores por dimensión
(``tecnologia=SAP,Oracle``) y la agenda los resuelve con un OR dentro de cada
una. Eso lo arma ``db.repositories.base.ambito_agenda_sql``, que
``tests/test_pursuits_agenda.py`` cubre como texto; aquí se ejecuta, que es lo
único que demuestra que el SQL es válido y que las dos consultas —la de
oportunidades y la de tareas— ven **el mismo universo**.

Las dos se comprueban con el mismo cuerpo parametrizado a propósito: el día que
una de ellas cambie de criterio, la otra la delata. Ése era el fallo concreto
que motivó el helper: con ``l.tecnologia = %s`` el filtro por SAP escondía los
expedientes multi-tecnología (``"SAP,Salesforce"``), y el mismo ámbito daba
recuentos distintos según por qué superficie entrara.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from services.watchlist_rules import WatchlistRule
from shared.dto import PursuitCreate

_SAP = "LIC-AMB-SAP"
_MULTI = "LIC-AMB-MULTI"
_ORACLE = "LIC-AMB-ORACLE"
_SIN_DATO = "LIC-AMB-SIN-DATO"
_CERRADA = "LIC-AMB-CERRADA"


def test_senales_descartan_cierres_intradia_antes_del_limite(tmp_db) -> None:
    from datetime import UTC, datetime, timedelta

    from db.database import connect
    from db.repositories.agenda import signal_rows
    from shared.dates import hoy_peninsular

    ahora = datetime.now(UTC)
    with connect() as conn:
        for nombre, fecha in (
            ("ANTES", (ahora - timedelta(minutes=1)).isoformat()),
            ("DESPUES", (ahora + timedelta(minutes=1)).isoformat()),
            ("SIN-HORA", hoy_peninsular(ahora).isoformat()),
        ):
            conn.execute(
                "INSERT INTO licitaciones "
                "(id_externo, titulo, estado, fecha_limite, fecha_extraccion) "
                "VALUES (%s, 'Soporte TI', 'PUB', %s, %s)",
                (nombre, fecha, ahora.isoformat()),
            )
    filas = signal_rows([], user_id=1, organization_id=1, limit=2)
    assert {fila["id_externo"] for fila in filas} == {"DESPUES", "SIN-HORA"}


def _user(email: str) -> int:
    from db.users import create_user

    return create_user(email=email, password_hash="test-hash")  # pragma: allowlist secret


def _licitacion(id_externo: str, *, tecnologia: str | None, ccaa: str | None) -> None:
    from db.database import connect

    with connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, organo_contratacion, tecnologia, ccaa, importe, url, "
            " fecha_limite, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                id_externo,
                f"Expediente {id_externo}",
                "Xunta de Galicia",
                tecnologia,
                ccaa,
                120_000.0,
                f"https://example.test/{id_externo}",
                "2026-11-15T10:00:00+00:00",
                "2026-09-01T10:00:00+00:00",
            ),
        )


@dataclass(frozen=True)
class _Escenario:
    owner: int
    otro: int
    organizacion: int


@pytest.fixture()
def escenario(tmp_db: tuple[ModuleType, Path]) -> Iterator[_Escenario]:
    """Cuatro oportunidades abiertas con una tarea cada una, y una cerrada.

    ``_MULTI`` es la fila que importa: su ``tecnologia`` es ``"SAP,Salesforce"``
    —lo que de verdad guarda la columna— y tiene que aparecer tanto filtrando
    por SAP como por Salesforce.
    """
    from services.pursuits import create_pursuit

    owner = _user("owner-ambito@example.test")
    otro = _user("otro-ambito@example.test")
    repo = OrganizationRepository()
    organizacion = int(repo.create_organization("Equipo ámbito", owner)["id"])
    repo.add_membership(organizacion, otro, "member")

    _licitacion(_SAP, tecnologia="SAP", ccaa="Galicia")
    _licitacion(_MULTI, tecnologia="SAP,Salesforce", ccaa="Madrid")
    _licitacion(_ORACLE, tecnologia="Oracle", ccaa="Galicia")
    _licitacion(_SIN_DATO, tecnologia=None, ccaa=None)
    _licitacion(_CERRADA, tecnologia="SAP", ccaa="Galicia")

    tareas = PursuitTasksRepository()
    for licitacion_id in (_SAP, _MULTI, _ORACLE, _SIN_DATO, _CERRADA):
        # `_ORACLE` es del otro miembro: sirve para el filtro por responsable.
        responsable = otro if licitacion_id == _ORACLE else owner
        creado, _nuevo = create_pursuit(
            owner,
            PursuitCreate(
                licitacion_id=licitacion_id,
                organization_id=organizacion,
                responsible_user_id=responsable,
            ),
        )
        tareas.create(
            pursuit_id=int(creado.id),
            organization_id=organizacion,
            titulo=f"Preparar {licitacion_id}",
            vence="2026-10-01",
        )

    from db.database import connect

    with connect() as conn:
        conn.execute(
            "UPDATE pursuits SET status = 'lost' WHERE organization_id = %s AND licitacion_id = %s",
            (organizacion, _CERRADA),
        )
    yield _Escenario(owner, otro, organizacion)


@pytest.fixture(params=["pursuits", "tareas"])
def consulta(request: pytest.FixtureRequest, escenario: _Escenario) -> Callable[..., list[str]]:
    """Los expedientes que devuelve cada una de las dos consultas de la agenda."""
    repo: Any = PursuitRepository() if request.param == "pursuits" else PursuitTasksRepository()

    def _ids(**ambito: Any) -> list[str]:
        filas, _truncado = repo.agenda_rows(escenario.organizacion, **ambito)
        return sorted(str(fila["licitacion_id"]) for fila in filas)

    return _ids


# ── El mismo universo para oportunidades y tareas ─────────────────────────


def test_sin_ambito_entran_todas_las_abiertas(consulta: Callable[..., list[str]]) -> None:
    """La cerrada no: ni ella ni su tarea son trabajo por hacer."""
    assert consulta() == sorted([_SAP, _MULTI, _ORACLE, _SIN_DATO])


def test_la_tecnologia_encuentra_los_expedientes_multi_tecnologia(
    consulta: Callable[..., list[str]],
) -> None:
    """El caso que la igualdad escondía: ``"SAP,Salesforce"`` es también SAP."""
    assert consulta(tecnologias=["SAP"]) == sorted([_SAP, _MULTI])
    assert consulta(tecnologias=["Salesforce"]) == [_MULTI]


def test_varias_tecnologias_son_un_or(consulta: Callable[..., list[str]]) -> None:
    assert consulta(tecnologias=["Oracle", "Salesforce"]) == sorted([_ORACLE, _MULTI])


def test_varias_ccaa_son_un_or(consulta: Callable[..., list[str]]) -> None:
    assert consulta(ccaas=["Galicia"]) == sorted([_SAP, _ORACLE])
    assert consulta(ccaas=["Galicia", "Madrid"]) == sorted([_SAP, _MULTI, _ORACLE])


def test_las_dos_dimensiones_se_cruzan(consulta: Callable[..., list[str]]) -> None:
    """OR dentro de cada dimensión, AND entre ellas."""
    assert consulta(tecnologias=["SAP"], ccaas=["Madrid"]) == [_MULTI]


def test_el_expediente_sin_el_dato_queda_fuera_del_filtro(
    consulta: Callable[..., list[str]],
) -> None:
    """Aquí el universo es el mercado: sin tecnología declarada no se afirma
    que sea SAP. (Los contratos propios de la cartera siguen otra regla, y la
    fija ``tests/test_pursuits_agenda.py``.)"""
    assert _SIN_DATO not in consulta(tecnologias=["SAP"])
    assert _SIN_DATO not in consulta(ccaas=["Galicia"])


def test_el_responsable_acota_las_dos_consultas(
    consulta: Callable[..., list[str]], escenario: _Escenario
) -> None:
    """«Solo mías» se mide por el responsable de la **oportunidad**."""
    assert consulta(responsible_user_id=escenario.otro) == [_ORACLE]
    assert _ORACLE not in consulta(responsible_user_id=escenario.owner)


def test_el_tope_se_declara_en_vez_de_presentarse_como_el_total(escenario: _Escenario) -> None:
    """``(filas, truncado)``: un corte silencioso daría KPIs bajos sin avisar."""
    repo: Any = PursuitRepository()
    filas, truncado = repo.agenda_rows(escenario.organizacion, limit=2)
    assert (len(filas), truncado) == (2, True)

    completas, sin_cortar = repo.agenda_rows(escenario.organizacion, limit=50)
    assert (len(completas), sin_cortar) == (4, False)


# ── Lo que sólo mira la consulta de tareas ────────────────────────────────


def test_la_fila_de_una_tarea_trae_los_campos_de_su_oportunidad(
    escenario: _Escenario,
) -> None:
    """Con los **mismos alias** que la consulta de pursuits: el servicio
    construye las dos filas de agenda con el mismo constructor, y un alias
    distinto sería un campo vacío sin que nada avisara."""
    filas, _truncado = PursuitTasksRepository().agenda_rows(escenario.organizacion)
    fila = next(f for f in filas if str(f["licitacion_id"]) == _MULTI)

    assert fila["tarea_texto"] == f"Preparar {_MULTI}"
    assert str(fila["tarea_vence"])[:10] == "2026-10-01"
    assert fila["tarea_estado"] == "pendiente"
    assert fila["titulo"] == f"Expediente {_MULTI}"
    assert fila["organo"] == "Xunta de Galicia"
    assert (fila["ccaa"], fila["tecnologia"]) == ("Madrid", "SAP,Salesforce")
    assert fila["importe_eur"] == 120_000.0
    assert fila["url"] == f"https://example.test/{_MULTI}"
    assert int(fila["version"]) >= 1
    assert fila["responsible_user_id"] == escenario.owner


def test_una_tarea_cerrada_o_borrada_deja_de_ser_trabajo_pendiente(
    escenario: _Escenario,
) -> None:
    repo = PursuitTasksRepository()
    filas, _t = repo.agenda_rows(escenario.organizacion)
    por_expediente = {str(f["licitacion_id"]): int(f["tarea_id"]) for f in filas}

    repo.update(escenario.organizacion, por_expediente[_SAP], estado="hecha")
    repo.delete(escenario.organizacion, por_expediente[_ORACLE])

    quedan, _t2 = repo.agenda_rows(escenario.organizacion)
    assert sorted(str(f["licitacion_id"]) for f in quedan) == sorted([_MULTI, _SIN_DATO])


def test_las_tareas_sin_fecha_van_al_final(escenario: _Escenario) -> None:
    """Mismo criterio que la agenda: sin vencimiento no es «hoy»."""
    repo = PursuitTasksRepository()
    filas, _t = repo.agenda_rows(escenario.organizacion)
    sin_fecha = next(int(f["tarea_id"]) for f in filas if str(f["licitacion_id"]) == _SAP)
    repo.update(escenario.organizacion, sin_fecha, limpiar_vence=True)

    ordenadas, _t2 = repo.agenda_rows(escenario.organizacion)

    assert int(ordenadas[-1]["tarea_id"]) == sin_fecha
    assert ordenadas[-1]["tarea_vence"] is None


# ── Lo que la fila sabe de su expediente ──────────────────────────────────


def _adjudicar(licitacion_id: str, *nombres: str) -> None:
    from db.database import connect

    with connect() as conn:
        for nombre in nombres:
            conn.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion) "
                "VALUES (%s, %s, %s)",
                (licitacion_id, nombre, "2026-09-20T10:00:00+00:00"),
            )


def test_la_fila_trae_el_estado_y_los_adjudicatarios_de_su_expediente(
    escenario: _Escenario,
) -> None:
    """Es lo que saca del tramo «Sin fecha» a una oportunidad ya adjudicada.

    La agenda miraba solo la oportunidad: un expediente resuelto hacía años
    seguía pintándose como trabajo pendiente. El estado y los adjudicatarios
    salen de la misma consulta, sin una ida a la base por fila.
    """
    from db.database import connect

    with connect() as conn:
        conn.execute("UPDATE licitaciones SET estado = 'RES' WHERE id_externo = %s", (_SAP,))
    # Un mismo adjudicatario en dos filas (dos lotes, dos importes) sale una vez.
    _adjudicar(_SAP, "Indra", "Accenture", "Indra")

    filas, _truncado = PursuitRepository().agenda_rows(escenario.organizacion)
    por_expediente = {str(fila["licitacion_id"]): fila for fila in filas}

    assert por_expediente[_SAP]["tender_estado"] == "RES"
    assert por_expediente[_SAP]["adjudicatarios"] == "Accenture, Indra"
    # Sin estado y sin adjudicación no se inventa ninguno de los dos.
    assert por_expediente[_MULTI]["tender_estado"] is None
    assert por_expediente[_MULTI]["adjudicatarios"] is None


def test_la_adjudicacion_del_expediente_no_cierra_la_oportunidad_de_un_lote(
    escenario: _Escenario,
) -> None:
    """Una adjudicación sin lote no se le atribuye a la oportunidad de un lote.

    La fila no dice de qué lote es, así que no se afirma ningún adjudicatario:
    decir «adjudicada a Indra» de un lote que sigue abierto la sacaría de la
    semana.
    """
    from db.database import connect

    with connect() as conn:
        conn.execute(
            "UPDATE pursuits SET lote_numero = '2' "
            "WHERE organization_id = %s AND licitacion_id = %s",
            (escenario.organizacion, _SAP),
        )
    _adjudicar(_SAP, "Indra")

    filas, _truncado = PursuitRepository().agenda_rows(escenario.organizacion)
    [fila] = [f for f in filas if str(f["licitacion_id"]) == _SAP]

    assert fila["adjudicatarios"] is None


def _lotes_con_adjudicacion(licitacion_id: str, adjudicaciones: dict[str, str]) -> None:
    """Dos lotes en el expediente y, por cada número dado, su adjudicatario."""
    from db.database import connect

    with connect() as conn:
        ids: dict[str, int] = {}
        for numero in ("1", "2"):
            row = conn.execute(
                "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (licitacion_id, numero, f"Lote {numero}", "2026-09-20T10:00:00+00:00"),
            ).fetchone()
            assert row is not None
            ids[numero] = int(row[0])
        for numero, nombre in adjudicaciones.items():
            conn.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, lote_id, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s)",
                (licitacion_id, nombre, ids[numero], "2026-09-20T10:00:00+00:00"),
            )


def _agenda_con_lote(escenario: _Escenario, licitacion_id: str, lote: str) -> dict[str, Any]:
    from db.database import connect

    with connect() as conn:
        conn.execute(
            "UPDATE pursuits SET lote_numero = %s "
            "WHERE organization_id = %s AND licitacion_id = %s",
            (lote, escenario.organizacion, licitacion_id),
        )
    filas, _truncado = PursuitRepository().agenda_rows(escenario.organizacion)
    [fila] = [f for f in filas if str(f["licitacion_id"]) == licitacion_id]
    return fila


def test_la_adjudicacion_de_su_lote_cierra_la_oportunidad_de_un_lote(
    escenario: _Escenario,
) -> None:
    """Con la adjudicación atada a su lote, la agenda sí puede afirmarla."""
    _lotes_con_adjudicacion(_SAP, {"2": "Indra"})

    fila = _agenda_con_lote(escenario, _SAP, "2")

    assert fila["adjudicatarios"] == "Indra"


def test_la_adjudicacion_de_otro_lote_no_cierra_la_oportunidad(
    escenario: _Escenario,
) -> None:
    """Quién se llevó el lote 1 no dice nada del lote 2."""
    _lotes_con_adjudicacion(_SAP, {"1": "Indra"})

    fila = _agenda_con_lote(escenario, _SAP, "2")

    assert fila["adjudicatarios"] is None


# ── El cierre asistido aplica la misma regla de lote que la agenda ─────────


def _con_adjudicacion(escenario: _Escenario, licitacion_id: str) -> list[dict[str, Any]]:
    """Las filas de ``open_with_award_rows`` de ese expediente en la organización."""
    return [
        dict(f)
        for f in PursuitRepository().open_with_award_rows()
        if str(f["licitacion_id"]) == licitacion_id
        and int(f["organization_id"]) == escenario.organizacion
    ]


def test_el_cierre_asistido_no_avisa_al_lote_por_la_adjudicacion_de_otro(
    escenario: _Escenario,
) -> None:
    """Quién se llevó el lote 1 no cierra la oportunidad del lote 2."""
    _lotes_con_adjudicacion(_SAP, {"1": "Indra"})
    _agenda_con_lote(escenario, _SAP, "2")

    assert _con_adjudicacion(escenario, _SAP) == []


def test_el_cierre_asistido_no_atribuye_al_lote_una_adjudicacion_sin_lote(
    escenario: _Escenario,
) -> None:
    _adjudicar(_SAP, "Indra")
    _agenda_con_lote(escenario, _SAP, "2")

    assert _con_adjudicacion(escenario, _SAP) == []


def test_el_cierre_asistido_avisa_al_lote_solo_con_su_adjudicatario(
    escenario: _Escenario,
) -> None:
    _lotes_con_adjudicacion(_SAP, {"1": "Accenture", "2": "Indra"})
    _agenda_con_lote(escenario, _SAP, "2")

    [fila] = _con_adjudicacion(escenario, _SAP)

    assert fila["adjudicatarios"] == "Indra"


def test_el_cierre_asistido_sin_lote_sigue_viendo_todo_el_expediente(
    escenario: _Escenario,
) -> None:
    _lotes_con_adjudicacion(_SAP, {"1": "Accenture", "2": "Indra"})

    [fila] = _con_adjudicacion(escenario, _SAP)

    assert fila["adjudicatarios"] == "Accenture, Indra"


def test_el_importe_del_aviso_no_suma_una_ute_por_miembro(escenario: _Escenario) -> None:
    """La fuente repite el importe íntegro en la fila de cada miembro de la UTE."""
    from db.database import connect

    _lotes_con_adjudicacion(_SAP, {"1": "Accenture", "2": "Indra"})
    with connect() as conn:
        # Lote 1 a una UTE de dos por 100.000 €; lote 2, a uno solo por lo mismo.
        conn.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, lote_id, fecha_extraccion) "
            "SELECT licitacion_id, 'Socia SA', lote_id, fecha_extraccion "
            "FROM adjudicaciones WHERE licitacion_id = %s AND nombre = 'Accenture'",
            (_SAP,),
        )
        conn.execute(
            "UPDATE adjudicaciones SET importe_adjudicado = 100000 WHERE licitacion_id = %s",
            (_SAP,),
        )

    [fila] = _con_adjudicacion(escenario, _SAP)

    assert fila["importe_total"] == 200_000.0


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


def _senales_de(regla: WatchlistRule) -> set[str]:
    """Siembra dos expedientes vivos y devuelve los que la agenda señala."""
    from datetime import timedelta

    from db.database import connect
    from services.pursuits_agenda_montaje import _agenda_senales
    from shared.dates import hoy_peninsular

    hoy = hoy_peninsular()
    with connect() as conn:
        for id_externo, titulo, organo, tecnologia, dias in (
            ("SEN-SAP", "Soporte SAP S/4HANA", "Ayuntamiento de Vigo", "SAP", 3),
            ("SEN-ORA", "Licencias Oracle", "Xunta de Galicia", "Oracle,SAP", 20),
        ):
            conn.execute(
                "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, "
                "tecnologia, estado, fecha_limite, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, 'PUB', %s, %s)",
                (
                    id_externo,
                    titulo,
                    organo,
                    tecnologia,
                    (hoy + timedelta(days=dias)).isoformat(),
                    "2026-09-01T10:00:00+00:00",
                ),
            )
    senales, _truncadas = _agenda_senales([regla], 1, 1, hoy, tecnologias=[], ccaas=[])
    return {str(s.licitacion_id) for s in senales}


@pytest.mark.parametrize(
    ("regla", "esperadas"),
    [
        # La alerta por defecto: solo tecnología. Listaba todo el corpus.
        pytest.param(WatchlistRule(id=1, tecnologia="Oracle"), {"SEN-ORA"}, id="tecnologia"),
        pytest.param(WatchlistRule(id=1, keyword="s/4hana"), {"SEN-SAP"}, id="keyword_sin_caja"),
        pytest.param(WatchlistRule(id=1, organo="Xunta de Galicia"), {"SEN-ORA"}, id="organo"),
        pytest.param(WatchlistRule(id=1, plazo_min_dias=10), {"SEN-ORA"}, id="plazo_min"),
        pytest.param(WatchlistRule(id=1, tecnologia="SAP"), {"SEN-SAP", "SEN-ORA"}, id="csv"),
    ],
)
def test_la_senal_aplica_todos_los_criterios_de_la_regla(
    tmp_db: tuple[ModuleType, Path], regla: WatchlistRule, esperadas: set[str]
) -> None:
    """Mismo predicado que la vista previa y las alertas de la regla."""
    assert _senales_de(regla) == esperadas
