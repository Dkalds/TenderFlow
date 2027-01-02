"""Unit tests de la agenda de Mi Pipeline (``services.pursuits_agenda_montaje`` y sus
piezas en ``services.pursuits_agenda``).

Las bandas de urgencia, el orden y la fusión son el contrato que el frontend
renderiza sin recalcular (ADR-014). Lo que se fija aquí, sobre todo, es que cada
compromiso conserve su reloj (``due_kind``): el plazo de presentación de un
pursuit, el vencimiento de una tarea y la ventana de relicitación de un contrato
propio son tres cosas distintas.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any

import pytest

import services.pursuits_agenda as spa
import services.pursuits_agenda_montaje as sp
import services.pursuits_reglas as reglas
import shared.dates
from db.repositories.base import ambito_agenda_sql
from services.cartera import ContratoCartera
from services.relicitacion import ConcursoPublicado, TablaRelicitacion
from services.watchlist_rules import WatchlistRule
from tests.dobles_tenencia import alcance_fijo
from tests.relicitacion_comun import tabla_de_ejemplo

HOY = date(2026, 8, 13)


def _pursuit_row(**overrides: Any) -> dict[str, Any]:
    return {
        "pursuit_id": 11,
        "licitacion_id": "EXP-1",
        "titulo": "Mantenimiento S/4",
        "tender_deadline": None,
        "importe_eur": 100_000.0,
        "organo": "Junta",
        "ccaa": "Andalucía",
        "tecnologia": "SAP",
        "url": "https://example.org",
        "responsible_user_id": 3,
        "responsible_name": "Dana",
        "status": "preparing",
        "decision": "go",
        "next_action": None,
        "next_action_due": None,
        "version": 2,
        **overrides,
    }


def _tarea_row(**overrides: Any) -> dict[str, Any]:
    """Fila de ``PursuitTasksRepository.agenda_rows``: la tarea **y** su pursuit."""
    return {
        **_pursuit_row(),
        "tarea_id": 41,
        "tarea_texto": "Pedir el certificado de solvencia",
        "tarea_vence": None,
        "tarea_estado": "pendiente",
        "tarea_responsable_user_id": 3,
        **overrides,
    }


def _contrato(**overrides: Any) -> ContratoCartera:
    campos: dict[str, Any] = {
        "id": 77,
        "organization_id": 7,
        "pursuit_id": 11,
        "licitacion_id": "CTR-1",
        "titulo": "Soporte S/4 2024-2027",
        "organo_contratacion": "Junta",
        "tecnologia": "SAP",
        "ccaa": "Andalucía",
        "url": "https://example.org/ctr-1",
        "importe_adjudicado": 480_000.0,
        "fecha_fin_efectiva": "2027-03-31",
        "fecha_fin_origen": "publicada",
        "prorrogas_aplicadas": 1,
        "relicitacion_desde": "2026-12-30",
        "relicitacion_hasta": "2027-06-30",
        "relicitacion_preparar": "2026-09-30",
        **overrides,
    }
    return ContratoCartera(**campos)


_SIN_VENTANA = dict.fromkeys(("relicitacion_desde", "relicitacion_hasta", "relicitacion_preparar"))
_YA_SALIO = {"relicitacion_licitacion_id": "EXP-NUEVO"}
_SIN_FECHAS = {"fecha_fin_efectiva": None, "fecha_fin_origen": None, **_SIN_VENTANA}


#: Una oportunidad abierta con el contrato ya adjudicado, al que le cabe una prórroga.
_CON_UNA_PRORROGA = {
    "anticipada": True,
    "cpv": "72250000",
    "sistema_contratacion": None,
    "fecha_inicio": None,
    "duracion_meses": 24.0,
    "importe_base_sin_iva": 100_000.0,
    "valor_estimado": 200_000.0,
}


def _item_pursuit(plazo: str | None = None, **fila: Any) -> Any:
    return spa._pursuit_item(_pursuit_row(tender_deadline=plazo, **fila), HOY)


def _item_tarea(vence: str | None, tarea_id: int = 41, **fila: Any) -> Any:
    return spa._tarea_item(
        _tarea_row(**fila), HOY, tarea_id=tarea_id, tarea_texto="Pedir solvencia", vence=vence
    )


def _item_contrato(**campos: Any) -> Any:
    return spa._contrato_item(_contrato(**campos), HOY)


# ── Bandas de urgencia ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("dias", "banda"),
    [
        (None, "sin_fecha"),
        (-30, "vencida"),
        (-1, "vencida"),
        (0, "hoy"),
        (1, "semana"),
        (7, "semana"),
        (8, "mes"),
        (30, "mes"),
        (31, "despues"),
        (365, "despues"),
    ],
)
def test_urgencia_bandas(dias: int | None, banda: str) -> None:
    assert spa._urgencia(dias) == banda


def test_la_agenda_no_confunde_hoy_con_todavia_presentable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Reloj(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Reloj:
            return cls(2026, 8, 13, 12, tzinfo=tz)

    monkeypatch.setattr(shared.dates, "datetime", Reloj)
    cierre = "2026-08-13T10:00:00Z"

    item = _item_pursuit(cierre)
    assert (item.dias_restantes, item.urgencia, item.banda) == (0, "vencida", "plazo_pasado")
    assert item.due_hora == "12:00"
    assert _item_pursuit(cierre, status="submitted").banda == "en_resolucion"


# ── Construcción de items ───────────────────────────────────────────────────


class TestItemPursuit:
    """Un pursuit vale por su plazo externo, y por nada más."""

    def test_due_date_es_solo_el_plazo_de_presentacion(self) -> None:
        """Ni el mínimo con ``next_action_due``: la acción tiene su fila ``tarea``."""
        item = _item_pursuit("2026-08-30T00:00:00+00:00", next_action_due="2026-08-15")
        assert (item.due_date, item.due_kind) == (date(2026, 8, 30), "plazo")
        assert (item.dias_restantes, item.urgencia) == (17, "mes")
        # El dato sigue viajando: es informativo, no es la fecha del compromiso.
        assert item.next_action_due == date(2026, 8, 15)

    def test_sin_plazo_va_a_sin_fecha_aunque_haya_accion_pendiente(self) -> None:
        item = _item_pursuit(next_action="Llamar al órgano", next_action_due="2026-08-15")
        assert (item.due_date, item.dias_restantes) == (None, None)
        assert (item.urgencia, item.due_kind) == ("sin_fecha", "plazo")

    def test_los_campos_de_la_oportunidad_viajan_enteros(self) -> None:
        item = _item_pursuit("2026-08-14")
        assert (item.pursuit_id, item.version, item.status) == (11, 2, "preparing")
        assert (item.responsible_user_id, item.responsible_name) == (3, "Dana")
        assert (item.tarea_id, item.tarea_texto, item.cartera_id) == (None, None, None)

    @pytest.mark.parametrize(
        ("plazo", "hora"),
        [
            # «Hoy» no distingue las 09:00 de la medianoche; la hora peninsular sí.
            ("2026-08-30T12:00:00+00:00", "14:00"),
            # Sin hora publicada no se inventa.
            ("2026-08-30", None),
        ],
    )
    def test_lleva_la_hora_peninsular_de_su_plazo(self, plazo: str, hora: str | None) -> None:
        item = _item_pursuit(plazo)
        assert (item.due_date, item.due_hora) == (date(2026, 8, 30), hora)


class TestItemTarea:
    """Cada acción interna es su propio compromiso, con su propio vencimiento."""

    def test_hereda_la_oportunidad_y_lleva_su_vencimiento(self) -> None:
        item = _item_tarea("2026-08-14")
        assert item.kind == "tarea"
        assert (item.due_date, item.due_kind) == (date(2026, 8, 14), "accion")
        assert (item.dias_restantes, item.urgencia) == (1, "semana")
        assert (item.tarea_id, item.tarea_texto) == (41, "Pedir solvencia")
        assert item.due_hora is None
        # La oportunidad a la que pertenece, para que la fila enlace a su ficha.
        assert (item.pursuit_id, item.licitacion_id, item.version) == (11, "EXP-1", 2)

    def test_sin_vencimiento_es_sin_fecha_y_no_hoy(self) -> None:
        """Una tarea sin fecha no es más urgente que una que vence mañana."""
        item = _item_tarea(None)
        assert (item.due_date, item.dias_restantes, item.urgencia) == (None, None, "sin_fecha")
        assert item.due_kind == "accion"


class TestFusionDeTareas:
    def test_una_fila_por_tarea_abierta(self) -> None:
        items = spa._agenda_tareas(
            [],
            [
                _tarea_row(tarea_id=41, tarea_vence="2026-08-14"),
                _tarea_row(tarea_id=42, tarea_vence="2026-08-20"),
            ],
            HOY,
        )
        assert [(i.tarea_id, i.due_date) for i in items] == [
            (41, date(2026, 8, 14)),
            (42, date(2026, 8, 20)),
        ]

    def test_la_next_action_manual_de_un_pursuit_sin_tareas_emite_una_sin_id(self) -> None:
        """Existe como compromiso, pero no hay fila de ``pursuit_tasks`` que editar."""
        [item] = spa._agenda_tareas(
            [_pursuit_row(next_action="Confirmar visita", next_action_due="2026-08-15")], [], HOY
        )
        assert (item.tarea_id, item.tarea_texto) == (None, "Confirmar visita")
        assert (item.due_date, item.due_kind) == (date(2026, 8, 15), "accion")

    def test_un_pursuit_con_tareas_no_repite_su_next_action(self) -> None:
        """``next_action`` se deriva de la tarea más urgente (C6.1): repetirla
        contaría dos veces el mismo compromiso."""
        items = spa._agenda_tareas(
            [_pursuit_row(next_action="Pedir el certificado de solvencia")],
            [_tarea_row(tarea_vence="2026-08-14")],
            HOY,
        )
        assert [i.tarea_id for i in items] == [41]

    def test_un_pursuit_sin_next_action_y_sin_tareas_no_emite_nada(self) -> None:
        assert spa._agenda_tareas([_pursuit_row()], [], HOY) == []

    def test_la_tarea_de_otro_pursuit_no_tapa_la_next_action_del_primero(self) -> None:
        """El cruce es por ``pursuit_id``, no «hay alguna tarea en la agenda»."""
        items = spa._agenda_tareas(
            [_pursuit_row(pursuit_id=11, next_action="Confirmar visita")],
            [_tarea_row(pursuit_id=12, licitacion_id="EXP-2")],
            HOY,
        )
        assert sorted((i.pursuit_id, i.tarea_id) for i in items) == [(11, None), (12, 41)]


class TestItemContrato:
    """La fecha de un contrato propio es la que obliga a moverse."""

    @pytest.mark.parametrize(
        ("campos", "due_date", "due_kind"),
        [
            pytest.param({}, date(2026, 9, 30), "relicitacion", id="cuando_toca_prepararse"),
            pytest.param(
                {**_SIN_VENTANA, **_YA_SALIO, "relicitacion_limite": "2026-10-01"},
                date(2026, 10, 1),
                "plazo",
                id="ya_ha_salido",
            ),
            pytest.param(
                {**_SIN_VENTANA, **_YA_SALIO, "relicitacion_limite": "2026-08-12"},
                date(2027, 3, 31),
                "fin_contrato",
                id="ya_ha_salido_y_cerrado",
            ),
            # Ya hay oportunidad abierta: lo que queda por vigilar es el fin.
            pytest.param(
                {"renovacion_pursuit_id": 99}, date(2027, 3, 31), "fin_contrato", id="preparada"
            ),
            pytest.param(_SIN_VENTANA, date(2027, 3, 31), "fin_contrato", id="sin_ventana"),
            # La cartera no inventa fecha de fin y la agenda tampoco.
            pytest.param(_SIN_FECHAS, None, "fin_contrato", id="sin_fecha_de_fin"),
        ],
    )
    def test_la_fecha(self, campos: dict[str, Any], due_date: date | None, due_kind: str) -> None:
        item = _item_contrato(**campos)
        assert (item.due_date, item.due_kind) == (due_date, due_kind)
        assert item.dias_restantes == (due_date and (due_date - HOY).days)
        assert item.banda == item.urgencia == ("despues" if due_date else "sin_fecha")
        assert item.renovacion_pursuit_id == campos.get("renovacion_pursuit_id")

    def test_lleva_los_campos_del_contrato_y_deja_vacios_los_del_pursuit_abierto(self) -> None:
        """``pursuit_id`` enlaza a la oportunidad ganada de origen, no a una abierta."""
        item = _item_contrato()
        assert item.kind == "contrato"
        assert (item.cartera_id, item.pursuit_id) == (77, 11)
        assert item.fecha_fin_efectiva == date(2027, 3, 31)
        assert item.relicitacion_desde == date(2026, 12, 30)
        assert item.relicitacion_hasta == date(2027, 6, 30)
        assert (item.prorrogas_aplicadas, item.fecha_fin_origen) == (1, "publicada")
        # Importe adjudicado, no presupuesto de licitación.
        assert item.importe_eur == 480_000.0
        assert {item.status, item.decision, item.next_action, item.version} == {None}
        assert (item.organo, item.ccaa) == ("Junta", "Andalucía")
        assert item.url == "https://example.org/ctr-1"


_POR_TECNOLOGIA = [{"tecnologia": "SAP,Oracle"}, {"tecnologia": "Salesforce"}]
_POR_CCAA = [{"ccaa": "Andalucía"}, {"ccaa": "Galicia"}, {"ccaa": "Madrid"}]


class TestAmbitoDeLosContratos:
    """El ámbito se aplica en Python, con el mismo criterio que el SQL."""

    @pytest.mark.parametrize(
        ("contratos", "tecnologias", "ccaas", "entran"),
        [
            pytest.param([{}, {"tecnologia": "Oracle"}], [], [], [0, 1], id="sin_ambito"),
            # Un expediente multi-tecnología cuenta para las dos, como en SQL.
            pytest.param(_POR_TECNOLOGIA, ["Oracle"], [], [0], id="tecnologia_en_el_csv"),
            pytest.param(_POR_TECNOLOGIA, ["SAP", "Salesforce"], [], [0, 1], id="tecnologias_or"),
            pytest.param(_POR_CCAA, [], ["Galicia", "Madrid"], [1, 2], id="ccaas_or"),
            pytest.param(
                [
                    {"ccaa": "Galicia", "tecnologia": "SAP"},
                    {"ccaa": "Galicia", "tecnologia": "Oracle"},
                ],
                ["SAP"],
                ["Galicia"],
                [0],
                id="se_cruzan",
            ),
            # A diferencia del `WHERE` sobre el mercado: lo que la organización ya
            # tiene firmado no se oculta por no saber su CCAA.
            pytest.param(
                [{"ccaa": None, "tecnologia": None}], ["SAP"], ["Galicia"], [0], id="sin_el_dato"
            ),
        ],
    )
    def test_que_contratos_entran(
        self,
        contratos: list[dict[str, Any]],
        tecnologias: list[str],
        ccaas: list[str],
        entran: list[int],
    ) -> None:
        cartera = [_contrato(licitacion_id=str(i), **c) for i, c in enumerate(contratos)]
        items = spa._agenda_contratos(cartera, HOY, tecnologias=tecnologias, ccaas=ccaas)
        assert [int(item.licitacion_id) for item in items] == entran

    def test_un_contrato_que_ya_termino_no_es_un_compromiso(self) -> None:
        """``listar_cartera`` no filtra por fecha: entraría uno que acabó hace años."""
        terminado = _contrato(
            licitacion_id="CTR-VIEJO",
            fecha_fin_efectiva="2019-12-31",
            relicitacion_desde="2020-06-30",
            relicitacion_hasta="2020-09-30",
        )
        items = spa._agenda_contratos([_contrato(), terminado], HOY, tecnologias=[], ccaas=[])
        assert [item.licitacion_id for item in items] == ["CTR-1"]
        assert spa._agenda_kpis(items).relicitaciones_abiertas == 0

    def test_uno_acabado_sigue_mientras_su_concurso_pueda_salir(self) -> None:
        """Puede estar prorrogado sin que se haya publicado: es cuando más falta hace verlo."""
        campos = {"fecha_fin_efectiva": "2026-06-30", "relicitacion_preparar": "2026-05-01"}
        acabado = _contrato(**campos)
        preparado = _contrato(**campos, licitacion_id="CTR-2", renovacion_pursuit_id=99)
        [item] = spa._agenda_contratos([acabado, preparado], HOY, tecnologias=[], ccaas=[])
        # No encabeza la agenda con cien días de retraso: el concurso aún no ha salido.
        assert (item.licitacion_id, item.banda, item.urgencia) == ("CTR-1", "mes", "mes")
        assert (item.due_date, item.due_kind) == (date(2026, 5, 1), "relicitacion")

    @pytest.mark.parametrize(
        ("fechas", "urgencia", "dias"),
        [
            # Sin fecha de fin no se puede afirmar que terminó, así que se queda.
            (_SIN_FECHAS, "sin_fecha", None),
            # El corte es `fin < hoy`: el último día el contrato sigue vivo.
            ({**_SIN_VENTANA, "fecha_fin_efectiva": HOY.isoformat()}, "hoy", 0),
        ],
        ids=["sin_fecha_de_fin", "vence_hoy"],
    )
    def test_el_que_no_ha_terminado_sigue_estando(
        self, fechas: dict[str, Any], urgencia: str, dias: int | None
    ) -> None:
        [item] = spa._agenda_contratos([_contrato(**fechas)], HOY, tecnologias=[], ccaas=[])
        assert (item.urgencia, item.dias_restantes) == (urgencia, dias)
        assert item.due_kind == "fin_contrato"


class TestAmbitoSql:
    """``ambito_agenda_sql``: qué universo da, en ``test_agenda_ambito_sql.py``."""

    @pytest.mark.parametrize(
        ("tecnologias", "ccaas"), [(None, None), ([], []), (["", "  "], [""])], ids=str
    )
    def test_los_valores_vacios_no_anaden_clausula(self, tecnologias: Any, ccaas: Any) -> None:
        assert ambito_agenda_sql("l", tecnologias=tecnologias, ccaas=ccaas) == ([], [])

    def test_los_valores_viajan_siempre_por_params(self) -> None:
        clauses, params = ambito_agenda_sql(
            "lic", tecnologias=["SAP'; DROP TABLE x--", "Oracle"], ccaas=["A", "B'--"]
        )
        assert "lic.tecnologia" in clauses[0]
        assert clauses[0].count("%s") == 2
        assert "DROP TABLE" not in clauses[0]
        assert clauses[1] == "lic.ccaa IN (%s, %s)"
        assert params == ["SAP'; DROP TABLE x--", "Oracle", "A", "B'--"]

    def test_una_sola_ccaa_conserva_la_igualdad(self) -> None:
        """Para no cambiarle el plan a las consultas que ya existían."""
        una = ambito_agenda_sql("l", tecnologias=None, ccaas=["Galicia"])
        assert una == (["l.ccaa = %s"], ["Galicia"])


# ── KPIs ────────────────────────────────────────────────────────────────────


def _item(kind: str, dias: int | None, licitacion_id: str = "A") -> Any:
    """Un item sin ``banda``, sólo con lo que miran el orden y los KPIs."""
    return _item_pursuit().model_copy(
        update={
            "kind": kind,
            "dias_restantes": dias,
            "urgencia": spa._urgencia(dias),
            "licitacion_id": licitacion_id,
            "banda": None,
        }
    )


class TestKpis:
    def test_vence_semana_mide_pursuits_e_incluye_los_vencidos(self) -> None:
        """Un plazo pasado sigue exigiendo acción: no desaparece por llegar tarde."""
        vencido = _item_pursuit("2026-08-10", importe_eur=50_000.0, decision="pending")
        lejano = _item_pursuit("2026-12-01", licitacion_id="EXP-2", pursuit_id=12)
        # Los relojes no se suman: una tarea que vence no es un plazo de presentación.
        tarea = _item_tarea("2026-08-14")

        kpis = spa._agenda_kpis([vencido, lejano, tarea, _item("senal", 1)])

        assert kpis.vence_semana == 1
        assert kpis.vence_semana_importe_eur == 50_000.0
        assert kpis.go_no_go_pendientes == 1
        assert kpis.senales_nuevas == 1

    def test_relicitaciones_abiertas_son_las_que_ya_toca_preparar(self) -> None:
        abierta = _item_contrato(relicitacion_preparar="2026-08-12")
        futura = _item_contrato(relicitacion_preparar="2026-09-12", licitacion_id="CTR-2")
        # Con la renovación ya preparada deja de ser pendiente.
        preparada = _item_contrato(
            relicitacion_preparar="2026-08-12", licitacion_id="CTR-3", renovacion_pursuit_id=5
        )

        assert spa._agenda_kpis([abierta, futura, preparada]).relicitaciones_abiertas == 1

    def test_sin_proxima_accion_no_cuenta_a_quien_tiene_una_tarea_abierta(self) -> None:
        """Un pursuit con tareas puede tener ``next_action`` vacía y sí tiene qué hacer."""
        con_tarea = _pursuit_row(pursuit_id=11, licitacion_id="EXP-1")
        sin_nada = _pursuit_row(pursuit_id=12, licitacion_id="EXP-2")
        con_texto = _pursuit_row(pursuit_id=13, licitacion_id="EXP-3", next_action="Llamar")
        rows = [con_tarea, sin_nada, con_texto]
        items = [spa._pursuit_item(row, HOY) for row in rows]
        items.extend(spa._agenda_tareas(rows, [_tarea_row()], HOY))

        assert spa._agenda_kpis(items).sin_proxima_accion == 1


# ── Banda y contadores: lo que la consola pinta sin recalcular ──────────────


class TestBanda:
    """``urgencia`` dice cuánto falta; ``banda``, en qué tramo va la fila.

    Dejan de coincidir cuando el plazo de presentación ya no es algo que se pueda
    cumplir: o pasó sin oferta, o la oferta ya está entregada.
    """

    @pytest.mark.parametrize(
        ("plazo", "status", "estado", "adjudicatarios", "banda", "urgencia", "cerrado"),
        [
            # Un plazo pasado sin presentar es un cierre pendiente.
            ("2026-08-01", "qualifying", None, None, "plazo_pasado", "vencida", False),
            # Con el plazo por delante la banda es la urgencia.
            ("2026-08-13", "preparing", None, None, "hoy", "hoy", False),
            ("2026-08-16", "preparing", None, None, "semana", "semana", False),
            ("2026-09-01", "preparing", None, None, "mes", "mes", False),
            ("2026-12-01", "preparing", None, None, "despues", "despues", False),
            (None, "preparing", None, None, "sin_fecha", "sin_fecha", False),
            # Un expediente abierto no cambia de tramo.
            ("2026-08-16", "qualifying", "PUB", None, "semana", "semana", False),
            ("2026-08-16", "qualifying", "EV", None, "semana", "semana", False),
            # Un estado de cierre cierra aunque el plazo no haya pasado, o no exista.
            ("2026-08-20", "qualifying", "RES", None, "plazo_pasado", "semana", True),
            ("2026-08-20", "qualifying", "ADJ", None, "plazo_pasado", "semana", True),
            ("2026-08-20", "qualifying", "ANUL", None, "plazo_pasado", "semana", True),
            (None, "identified", "RES", "Indra, Accenture", "plazo_pasado", "sin_fecha", True),
            # TED no mueve el estado del anuncio: la adjudicación llega aparte.
            ("2026-08-20", "qualifying", "PUB", "Indra", "plazo_pasado", "semana", True),
            # Una oferta presentada espera resolución, venza cuando venza.
            ("2026-08-01", "submitted", None, None, "en_resolucion", "vencida", False),
            ("2026-08-20", "submitted", None, None, "en_resolucion", "semana", False),
            (None, "submitted", None, None, "en_resolucion", "sin_fecha", False),
            # También con el expediente resuelto: falta registrar el resultado.
            (None, "submitted", "ADJ", "Indra", "en_resolucion", "sin_fecha", True),
        ],
    )
    def test_banda_de_una_oportunidad(
        self,
        plazo: str | None,
        status: str,
        estado: str | None,
        adjudicatarios: str | None,
        banda: str,
        urgencia: str,
        cerrado: bool,
    ) -> None:
        item = _item_pursuit(
            plazo, status=status, tender_estado=estado, adjudicatarios=adjudicatarios
        )
        assert (item.banda, item.urgencia) == (banda, urgencia)
        assert (item.expediente_cerrado, item.expediente_estado) == (cerrado, estado)
        assert item.adjudicatario == adjudicatarios
        assert item.dias_restantes == (plazo and (date.fromisoformat(plazo) - HOY).days)

    def test_una_tarea_vencida_sigue_siendo_vencida(self) -> None:
        """Llega tarde, pero todavía se puede hacer: eso sí es una urgencia."""
        assert _item_tarea("2026-08-10").banda == "vencida"


class TestAnticipada:
    """La oportunidad se abrió con el contrato ya adjudicado: se espera su relicitación."""

    def _anticipada(
        self, fin: str | None, tabla: TablaRelicitacion | None = None, **fila: Any
    ) -> Any:
        row = {
            "decision": "pending",
            "status": "identified",
            "tender_estado": "ADJ",
            "adjudicatarios": "Indra",
            **_CON_UNA_PRORROGA,
            "contrato_fin": fin,
            "contrato_fin_origen": "estimada_inicio" if fin else "desconocida",
        }
        fila = _pursuit_row(tender_deadline="2024-03-01", **{**row, **fila})
        [item] = spa._marcar([spa._pursuit_item(fila, HOY, tabla or tabla_de_ejemplo())])
        return item

    @pytest.mark.parametrize(
        ("fin", "banda", "due_date"),
        [
            pytest.param("2026-12-31", "despues", date(2027, 3, 2), id="aun_no_toca"),
            # Se está a tiempo, aunque el contrato haya acabado: no va en «Vencidas».
            pytest.param("2026-05-31", "mes", date(2026, 7, 31), id="ya_toca"),
            # El concurso ya no se espera. Sin día que esperar va abajo; en «Por
            # cerrar» se retiraría en bloque.
            pytest.param("2025-01-31", "sin_fecha", None, id="margen_pasado"),
            pytest.param(None, "sin_fecha", None, id="sin_fecha_de_fin"),
        ],
    )
    def test_su_fecha_es_cuando_prepararse(
        self, fin: str | None, banda: str, due_date: date | None
    ) -> None:
        item = self._anticipada(fin)
        assert (item.banda, item.due_kind, item.due_date) == (banda, "relicitacion", due_date)
        assert (item.urgencia, item.due_hora) == (banda, None)
        assert item.fecha_fin_efectiva == (date.fromisoformat(fin) if fin else None)
        assert item.relicitacion_n == (91 if fin else None)
        assert (item.expediente_cerrado, item.adjudicatario) == (True, "Indra")

    def test_si_el_concurso_ya_ha_salido_su_fecha_es_el_plazo(self) -> None:
        """Sigue siendo una relicitación: la oferta se presenta al expediente nuevo."""
        nuevo = ConcursoPublicado(licitacion_id="EXP-NUEVO", limite=date(2026, 8, 20))
        item = self._anticipada("2026-05-31", tabla_de_ejemplo(publicados={"EXP-1": nuevo}))
        assert (item.banda, item.due_kind) == ("semana", "relicitacion")
        assert (item.due_date, item.relicitacion_licitacion_id) == (nuevo.limite, "EXP-NUEVO")
        assert item.cuenta_en == ["sin_paso"]

    # La segunda toca esta semana: tampoco es una oferta que presentar.
    @pytest.mark.parametrize("fin", ["2026-12-31", "2026-06-15", "2026-05-31", None])
    def test_solo_cuenta_en_sin_proxima_accion(self, fin: str | None) -> None:
        """No hay pliego publicado: ni oferta que presentar ni Go/No-Go que decidir."""
        item = self._anticipada(fin)
        assert item.cuenta_en == ["sin_paso"]
        assert spa._agenda_kpis([item]).vence_semana == 0
        assert self._anticipada(fin, next_action="Llamar al órgano").cuenta_en == []

    def test_con_la_oferta_presentada_manda_la_oferta(self) -> None:
        item = self._anticipada("2027-05-31", status="submitted")
        assert (item.banda, item.due_kind, item.cuenta_en) == ("en_resolucion", "plazo", [])


class TestSdaVivo:
    """En un sistema dinámico se entra mientras dura, aunque ya haya admitidas."""

    def _sda(self, plazo: str | None, **fila: Any) -> Any:
        return _item_pursuit(
            plazo,
            tender_estado="ADJ",
            adjudicatarios="Indra",
            **{"anticipada": True, "admite_empresas": True, "contrato_fin": "2030-05-31", **fila},
        )

    @pytest.mark.parametrize(
        ("plazo", "banda", "dias"),
        # Pasada la primera fase, el repositorio no da plazo: no hay día que cumplir.
        [(None, "sin_fecha", None), ("2026-08-20", "semana", 7)],
    )
    def test_ni_cerrado_ni_vencido_ni_a_la_espera_de_relicitacion(
        self, plazo: str | None, banda: str, dias: int | None
    ) -> None:
        item = self._sda(plazo)
        assert (item.banda, item.urgencia, item.dias_restantes) == (banda, banda, dias)
        assert (item.due_kind, item.expediente_cerrado, item.adjudicatario) == (
            "plazo",
            False,
            None,
        )

    def test_con_la_solicitud_presentada_las_admitidas_no_son_el_resultado(self) -> None:
        item = self._sda(None, status="submitted")
        assert (item.banda, item.expediente_cerrado, item.adjudicatario) == (
            "en_resolucion",
            False,
            None,
        )


class TestContadores:
    """Cada fila dice en qué contadores cuenta, y el contador es ese recuento.

    La franja de la agenda filtra la lista al pulsarla: si el número y las filas
    salieran de dos reglas distintas, un chip diría «7» y enseñaría cinco.
    """

    def _viva(self, **overrides: Any) -> dict[str, Any]:
        viva = {"tender_deadline": "2026-08-16", "status": "qualifying", "decision": "pending"}
        return _pursuit_row(**{**viva, "importe_eur": 200_000.0, **overrides})

    @pytest.mark.parametrize(
        ("cambios", "cuenta_en"),
        [
            # Ni decisión pendiente ni «sin siguiente paso»: su paso es cerrarla.
            pytest.param({"tender_deadline": "2026-08-01"}, ["plazo_pasado"], id="plazo_pasado"),
            pytest.param(
                {"tender_deadline": None, "tender_estado": "RES", "adjudicatarios": "Indra"},
                ["plazo_pasado"],
                id="expediente_resuelto",
            ),
            pytest.param({}, ["go_no_go", "plazo_semana", "sin_paso"], id="viva"),
            pytest.param(
                {"tender_deadline": "2026-08-13"},
                ["go_no_go", "plazo_semana", "sin_paso"],
                id="vence_hoy",
            ),
            pytest.param(
                {"tender_deadline": "2026-09-30"}, ["go_no_go", "sin_paso"], id="plazo_lejano"
            ),
            # No queda plazo que cumplir ni decisión que tomar: queda esperar.
            pytest.param({"status": "submitted", "decision": "go"}, [], id="presentada"),
        ],
    )
    def test_en_que_cuenta_una_oportunidad(
        self, cambios: dict[str, Any], cuenta_en: list[str]
    ) -> None:
        [item] = spa._marcar([spa._pursuit_item(self._viva(**cambios), HOY)])
        assert sorted(item.cuenta_en) == cuenta_en

    def test_con_una_tarea_abierta_ya_tiene_siguiente_paso(self) -> None:
        row = self._viva()
        items = spa._marcar(
            [spa._pursuit_item(row, HOY), *spa._agenda_tareas([row], [_tarea_row()], HOY)]
        )
        assert "sin_paso" not in items[0].cuenta_en

    def test_la_tarea_de_hoy_o_vencida_cuenta_como_accion_vencida(self) -> None:
        vencimientos = ["2026-08-10", "2026-08-13", "2026-08-14", None]
        tareas = spa._marcar([_item_tarea(vence, i) for i, vence in enumerate(vencimientos)])
        assert [t.cuenta_en for t in tareas] == [["accion_vencida"], ["accion_vencida"], [], []]
        assert spa._agenda_kpis(tareas).acciones_hoy == 2

    def test_cada_contador_es_el_numero_de_filas_que_lo_llevan(self) -> None:
        pasado = self._viva(pursuit_id=1, licitacion_id="EXP-1", tender_deadline="2026-08-01")
        viva = self._viva(pursuit_id=2, licitacion_id="EXP-2", importe_eur=300_000.0)
        hoy = self._viva(pursuit_id=3, licitacion_id="EXP-3", tender_deadline="2026-08-13")
        presentada = self._viva(pursuit_id=4, licitacion_id="EXP-4", status="submitted")
        rows = [pasado, viva, hoy, presentada]
        items = [spa._pursuit_item(row, HOY) for row in rows]
        tarea_de_hoy = _tarea_row(pursuit_id=3, licitacion_id="EXP-3", tarea_vence="2026-08-12")
        items.extend(spa._agenda_tareas(rows, [tarea_de_hoy], HOY))

        marcados = spa._marcar(items)
        contadores = spa._agenda_contadores(marcados)

        for nombre in ("plazo_semana", "accion_vencida", "go_no_go", "sin_paso", "plazo_pasado"):
            en_filas = sum(nombre in fila.cuenta_en for fila in marcados)
            assert getattr(contadores, nombre) == en_filas, nombre
        assert (contadores.plazo_pasado, contadores.plazo_semana) == (1, 2)
        assert (contadores.go_no_go, contadores.sin_paso, contadores.accion_vencida) == (2, 1, 1)
        # Solo lo que todavía se puede presentar está «en juego».
        assert contadores.plazo_semana_importe_eur == 500_000.0

    def test_la_oportunidad_dice_cuantas_tareas_abiertas_tiene(self) -> None:
        """Para no repetir en cada tarea de qué oportunidad es: se cuenta en ella."""
        con = self._viva(pursuit_id=1, licitacion_id="EXP-1")
        sin = self._viva(pursuit_id=2, licitacion_id="EXP-2")
        manual = self._viva(pursuit_id=3, licitacion_id="EXP-3", next_action="Llamar")
        rows = [con, sin, manual]
        tareas = [_tarea_row(pursuit_id=1, licitacion_id="EXP-1", tarea_id=i) for i in (41, 42)]
        items = [spa._pursuit_item(row, HOY) for row in rows]

        marcados = spa._marcar([*items, *spa._agenda_tareas(rows, tareas, HOY)])

        assert [i.tareas_abiertas for i in marcados if i.kind == "pursuit"] == [2, 0, 1]
        assert {i.tareas_abiertas for i in marcados if i.kind == "tarea"} == {None}

    def test_los_kpis_de_siempre_no_cambian_de_significado(self) -> None:
        """``vence_semana`` sigue incluyendo lo vencido: es contrato publicado,
        aunque la consola ya lea ``contadores``."""
        marcados = spa._marcar([_item_pursuit("2026-08-01", status="qualifying")])
        assert spa._agenda_kpis(marcados).vence_semana == 1
        assert spa._agenda_contadores(marcados).plazo_semana == 0


# ── Orden ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "ordenar",
    [
        partial(sorted, key=spa._agenda_orden),
        # Quien construye filas sin ``banda`` no se queda sin orden.
        spa._ordenar_agenda,
    ],
    ids=["por_urgencia", "agenda_sin_banda"],
)
def test_sin_fecha_al_final_aunque_todo_lo_demas_este_vencido(ordenar: Callable[..., Any]) -> None:
    items = [_item("pursuit", None, "A"), _item("pursuit", -30, "B"), _item("pursuit", 5, "C")]
    assert [i.licitacion_id for i in ordenar(items)] == ["B", "C", "A"]


def test_primero_la_senal_que_cierra_antes_en_el_dia() -> None:
    horas = {"A": None, "B": "11:00", "C": "09:00"}
    items = [
        _item("senal", 0, clave).model_copy(update={"due_hora": hora})
        for clave, hora in horas.items()
    ]
    assert [i.licitacion_id for i in sorted(items, key=spa._agenda_orden)] == ["C", "B", "A"]


def test_a_igual_dia_manda_la_clase_y_despues_el_expediente() -> None:
    """Primero el plazo externo, después lo que hay que hacer, después lo
    propio que vence y al final lo que todavía no es compromiso."""
    orden = [
        ("pursuit", "EXP-1"),
        ("tarea", "EXP-1"),
        ("tarea", "EXP-9"),
        ("contrato", "EXP-1"),
        ("senal", "EXP-1"),
        ("renovacion", "EXP-1"),
    ]
    items = [_item(kind, 3, licitacion_id) for kind, licitacion_id in reversed(orden)]
    ordenados = sorted(items, key=spa._agenda_orden)
    assert [(i.kind, i.licitacion_id) for i in ordenados] == orden


class TestOrdenDeLaAgenda:
    """El orden completo: por banda, y dentro de ella por oportunidad."""

    def _pursuit(self, pursuit_id: int, plazo: str | None, **fila: Any) -> Any:
        return _item_pursuit(
            plazo, pursuit_id=pursuit_id, licitacion_id=f"EXP-{pursuit_id}", **fila
        )

    def _tarea(self, pursuit_id: int, tarea_id: int, vence: str) -> Any:
        return _item_tarea(
            vence, tarea_id, pursuit_id=pursuit_id, licitacion_id=f"EXP-{pursuit_id}"
        )

    def test_las_bandas_van_de_lo_que_se_puede_hacer_a_lo_que_solo_espera(self) -> None:
        orden = [
            self._pursuit(1, "2026-08-16"),
            # El plazo pasado va detrás de la semana y delante del mes: hay que cerrarlo.
            self._pursuit(2, "2026-07-01", status="identified"),
            self._pursuit(3, "2026-09-01"),
            self._pursuit(4, "2026-12-01"),
            self._pursuit(5, "2026-08-01", status="submitted"),
            self._pursuit(6, None),
        ]
        assert [i.pursuit_id for i in spa._ordenar_agenda(orden[::-1])] == [1, 2, 3, 4, 5, 6]

    def test_las_tareas_siguen_a_su_oportunidad_dentro_de_la_misma_banda(self) -> None:
        """Juntas se leen como un trabajo; sueltas, como cuatro títulos repetidos."""
        ordenados = spa._ordenar_agenda(
            [
                self._pursuit(1, "2026-08-18"),
                self._pursuit(2, "2026-08-19"),
                self._tarea(2, 21, "2026-08-15"),
                self._tarea(1, 11, "2026-08-17"),
                self._tarea(1, 12, "2026-08-16"),
            ]
        )
        assert [(i.kind, i.pursuit_id, i.tarea_id) for i in ordenados] == [
            # El grupo se coloca por su fila más próxima: la tarea del 15.
            ("pursuit", 2, None),
            ("tarea", 2, 21),
            ("pursuit", 1, None),
            ("tarea", 1, 12),
            ("tarea", 1, 11),
        ]

    def test_una_tarea_de_otra_banda_se_queda_en_la_suya(self) -> None:
        """La tarea de hoy no espera al plazo de dentro de tres semanas."""
        ordenados = spa._ordenar_agenda(
            [
                self._pursuit(1, "2026-09-05"),
                self._pursuit(2, "2026-08-16"),
                self._tarea(1, 11, "2026-08-13"),
            ]
        )
        assert [(i.kind, i.pursuit_id) for i in ordenados] == [
            ("tarea", 1),
            ("pursuit", 2),
            ("pursuit", 1),
        ]


# ── get_agenda: fusión con dependencias mockeadas ───────────────────────────


class _RepoStub:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.truncado = False
        self.kwargs: dict[str, Any] = {}

    def agenda_rows(self, organization_id: int, **kwargs: Any) -> tuple[list[dict[str, Any]], bool]:
        self.kwargs = {"organization_id": organization_id, **kwargs}
        return self.rows, self.truncado

    def licitacion_ids(self, organization_id: int) -> set[str]:
        return {str(row["licitacion_id"]) for row in self.rows}


def _en(dias: int) -> str:
    return (sp.hoy_peninsular() + timedelta(days=dias)).isoformat()


class _Dependencias:
    """Los dobles de una llamada a ``get_agenda``, para inspeccionarlos después."""

    def __init__(self) -> None:
        self.pursuits = _RepoStub([_pursuit_row(tender_deadline=_en(3))])
        self.tareas = _RepoStub([_tarea_row(tarea_vence=_en(2))])
        self.reglas = [
            WatchlistRule(id=5, nombre="SAP RRHH", keyword="SuccessFactors", active=True),
            WatchlistRule(id=6, nombre="Pausada", keyword="Oracle", active=False),
        ]
        self.reglas_consultadas: list[int | None] = []
        self.plazo_senal = _en(1)
        self.senales_kwargs: dict[str, Any] = {}
        self.renovaciones_kwargs: list[dict[str, Any]] = []
        self.carteras_pedidas: list[int] = []

    def listar_cartera(self, organization_id: int) -> list[ContratoCartera]:
        self.carteras_pedidas.append(organization_id)
        return [
            _contrato(
                relicitacion_preparar=_en(10),
                fecha_fin_efectiva=_en(100),
            )
        ]

    def predicado(self, regla: WatchlistRule, **kwargs: Any) -> list[Any] | None:
        self.reglas_consultadas.append(regla.id)
        return _PREDICADO_REAL(regla, **kwargs)

    def signal_rows(self, criterios: Any, **kwargs: Any) -> list[dict[str, Any]]:
        self.senales_kwargs = kwargs
        return [{"id_externo": "SEN-1", "fecha_limite": self.plazo_senal}]

    def renovaciones(self, **kwargs: Any) -> list[dict[str, Any]]:
        self.renovaciones_kwargs.append(kwargs)
        return [
            # Con pursuit en la organización: debe quedar fuera de la agenda.
            {"licitacion_id": "EXP-1", "fecha_fin_efectiva": _en(90)},
            {
                "licitacion_id": "REN-1",
                "empresa": "Competidor A",
                "importe_adjudicado": 2_000_000.0,
                "riesgo_cambio": 0.7,
                "fecha_fin_efectiva": _en(120),
            },
        ]


_PREDICADO_REAL = sp.predicado_de_regla


@pytest.fixture()
def deps(monkeypatch: pytest.MonkeyPatch) -> _Dependencias:
    dobles = _Dependencias()
    for nombre, doble in {
        "_repo": dobles.pursuits,
        "_tareas_repo": dobles.tareas,
        "alcance_resuelto": alcance_fijo(rol="member"),
        "lecturas_agrupadas": nullcontext,
        "list_rules": lambda user_id, organization_id=None: dobles.reglas,
        "listar_cartera": dobles.listar_cartera,
        # Los plazos del pliego se prueban con su lectura en `test_plazos_pursuits`.
        "hitos_pendientes": lambda *a, **k: [],
        "predicado_de_regla": dobles.predicado,
        "signal_rows": dobles.signal_rows,
    }.items():
        monkeypatch.setattr(sp, nombre, doble)
    monkeypatch.setattr(spa, "proximas_renovaciones", dobles.renovaciones)
    return dobles


def test_get_agenda_fusiona_los_cuatro_compromisos_propios(deps: _Dependencias) -> None:
    respuesta = sp.get_agenda(1, organization_id=7)

    assert respuesta.organization_id == 7
    # Señal (1d); la oportunidad (3d) con su tarea (2d) detrás, colocadas por
    # la tarea, que es la fila más próxima del grupo; contrato (toca a 10d).
    # Toda fila sale con su banda puesta: la consola no la deduce.
    assert [(item.kind, item.due_kind, item.banda) for item in respuesta.items] == [
        ("senal", "plazo", "semana"),
        ("pursuit", "plazo", "semana"),
        ("tarea", "accion", "semana"),
        ("contrato", "relicitacion", "mes"),
    ]
    assert respuesta.contadores.plazo_semana == 1
    # La regla pausada no cuenta: con cero activas la consola esconde el carril.
    assert respuesta.reglas_activas == 1
    assert deps.reglas_consultadas == [5]
    assert respuesta.kpis.senales_nuevas == 1
    assert respuesta.pursuits_total == 1
    assert (respuesta.pursuits_truncados, respuesta.senales_truncadas) == (False, False)
    assert respuesta.tareas_truncadas is False
    assert deps.carteras_pedidas == [7]
    # Una renovación ajena no es un compromiso: sin pedir el mercado ni se consulta.
    assert deps.renovaciones_kwargs == []
    assert deps.pursuits.kwargs["responsible_user_id"] is None
    assert deps.tareas.kwargs["responsible_user_id"] is None


def test_get_agenda_estima_la_relicitacion_de_las_anticipadas(
    deps: _Dependencias, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sp, "tabla_vigente", tabla_de_ejemplo)
    fila = _pursuit_row(**_CON_UNA_PRORROGA, contrato_fin=_en(30), contrato_fin_origen="real")
    monkeypatch.setattr(sp, "_repo", _RepoStub([fila]))

    [item] = [i for i in sp.get_agenda(1, organization_id=7).items if i.kind == "pursuit"]

    assert (item.due_kind, item.relicitacion_n, item.dias_restantes) == ("relicitacion", 91, 91)


def test_get_agenda_con_mercado_anade_las_renovaciones_sin_pursuit(deps: _Dependencias) -> None:
    respuesta = sp.get_agenda(1, organization_id=7, incluir_mercado=True)

    # `EXP-1` ya tiene pursuit en la organización: no se ofrece dos veces.
    [renovacion] = [item for item in respuesta.items if item.kind == "renovacion"]
    assert renovacion.licitacion_id == "REN-1"
    assert renovacion.adjudicatario == "Competidor A"
    assert renovacion.due_kind == "fin_contrato"
    assert respuesta.renovaciones_horizonte_meses == spa.AGENDA_RENOVACIONES_MESES


def test_get_agenda_solo_mios_limita_pursuits_y_tareas(deps: _Dependencias) -> None:
    """Los contratos no: son de la organización, no de una persona."""
    sp.get_agenda(1, organization_id=7, solo_mios=True)

    assert deps.pursuits.kwargs["responsible_user_id"] == 1
    assert deps.tareas.kwargs["responsible_user_id"] == 1
    assert deps.carteras_pedidas == [7]


@pytest.mark.parametrize(
    ("tecnologia", "ccaa", "tecnologias", "ccaas"),
    [
        ("SAP", "Galicia", ["SAP"], ["Galicia"]),
        (" SAP , Oracle ", " Galicia ,, Madrid ", ["SAP", "Oracle"], ["Galicia", "Madrid"]),
        (None, None, [], []),
        ("", ",", [], []),
    ],
)
def test_get_agenda_explota_el_ambito_en_listas(
    deps: _Dependencias,
    tecnologia: str | None,
    ccaa: str | None,
    tecnologias: list[str],
    ccaas: list[str],
) -> None:
    """El mismo ámbito llega a las tres consultas: si una lo leyera distinto,
    el mismo filtro daría universos distintos según el ``kind``."""
    sp.get_agenda(1, organization_id=7, tecnologia=tecnologia, ccaa=ccaa)

    for kwargs in (deps.pursuits.kwargs, deps.tareas.kwargs, deps.senales_kwargs):
        assert kwargs["tecnologias"] == tecnologias
        assert kwargs["ccaas"] == ccaas


def test_get_agenda_con_varias_ccaa_acota_los_contratos_y_consulta_el_mercado_por_region(
    deps: _Dependencias,
) -> None:
    """``proximas_renovaciones`` filtra por **una** CCAA; la unión se reordena."""
    respuesta = sp.get_agenda(
        1, organization_id=7, ccaa="Galicia,Madrid", tecnologia="SAP,Oracle", incluir_mercado=True
    )

    assert [k["ccaa"] for k in deps.renovaciones_kwargs] == ["Galicia", "Madrid"]
    assert deps.renovaciones_kwargs[0]["tecnologias"] == ["SAP", "Oracle"]
    # El contrato de la cartera es de Andalucía.
    assert "contrato" not in {item.kind for item in respuesta.items}


def test_get_agenda_declara_el_corte_de_tareas(deps: _Dependencias) -> None:
    """Un tope alcanzado se declara; presentar el corte como el total es mentir."""
    deps.tareas.truncado = True
    deps.reglas = []

    respuesta = sp.get_agenda(1, organization_id=7)

    assert respuesta.tareas_truncadas is True
    assert respuesta.pursuits_truncados is False
    assert respuesta.reglas_activas == 0


def test_get_agenda_la_senal_lleva_la_hora_de_su_plazo(deps: _Dependencias) -> None:
    deps.plazo_senal = f"{_en(1)}T10:00:00+00:00"

    respuesta = sp.get_agenda(1, organization_id=7)

    [senal] = [item for item in respuesta.items if item.kind == "senal"]
    # Las 10:00 UTC son las 11:00 o las 12:00 peninsulares, según la época.
    assert senal.due_hora in {"11:00", "12:00"}
    assert senal.banda == "semana"


def test_get_agenda_cuenta_los_dias_desde_el_hoy_peninsular(
    deps: _Dependencias, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pasada la medianoche peninsular, el plazo de hoy es «hoy» y no «1 d», aunque
    en UTC todavía sea ayer."""
    monkeypatch.setattr(sp, "hoy_peninsular", lambda: date(2026, 10, 15))
    deps.pursuits.rows = [_pursuit_row(tender_deadline="2026-10-15")]
    deps.tareas.rows = []

    respuesta = sp.get_agenda(1, organization_id=7)

    [oportunidad] = [item for item in respuesta.items if item.kind == "pursuit"]
    assert (oportunidad.dias_restantes, oportunidad.banda) == (0, "hoy")


def test_agenda_senales_salta_la_regla_que_no_se_puede_evaluar_o_no_casa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un scorer caído (``banda_min``) o una banda sin candidatas no señalan nada."""

    def _predicado(regla: WatchlistRule, **_kwargs: object) -> None:
        if regla.id == 1:
            raise RuntimeError("scorer caído")

    consultas: list[object] = []
    monkeypatch.setattr(sp, "predicado_de_regla", _predicado)
    monkeypatch.setattr(sp, "signal_rows", lambda c, **_k: consultas.append(c) or [])
    reglas = [WatchlistRule(id=i, banda_min="Caliente") for i in (1, 2)]

    senales, truncadas = sp._agenda_senales(reglas, 1, 7, HOY, tecnologias=[], ccaas=[])

    assert (senales, truncadas, consultas) == ([], False, [])


# ── Actualizar: normalización y salto a preparación con el GO ───────────────


def _cambios(parche: dict[str, Any], **actual: Any) -> dict[str, Any]:
    nueva = {
        "status": "identified",
        "decision": "pending",
        "decision_reason": None,
        "outcome": "pending",
        "next_action": None,
        "next_action_due": None,
        "submitted_at": None,
        "closed_at": None,
        "version": 1,
    }
    return reglas._normalize_and_validate_update({**nueva, **actual}, parche, organization_id=7)


def test_update_normaliza_next_action_y_serializa_fecha() -> None:
    changes = _cambios({"next_action": "  Subir oferta  ", "next_action_due": date(2026, 8, 20)})
    assert changes["next_action"] == "Subir oferta"
    # TEXT ISO en BD: comparable en el diff y serializable en el evento JSON.
    assert changes["next_action_due"] == "2026-08-20"


class TestSaltoConGo:
    """Con el GO tomado, las fases anteriores ya no tienen nada que frenar.

    Los saltos que siguen prohibidos, en ``test_pursuits_rules.py``.
    """

    @pytest.mark.parametrize("fase", ["identified", "qualifying", "go_no_go"])
    def test_el_go_lleva_a_preparacion_desde_cualquier_fase_anterior(self, fase: str) -> None:
        go = {"status": "preparing", "decision": "go", "decision_reason": "Encaja"}
        cambios = _cambios(go, status=fase)
        assert (cambios["status"], cambios["decision"]) == ("preparing", "go")
        assert cambios["decision_at"] is not None

    def test_un_go_ya_registrado_tambien_deja_saltar(self) -> None:
        cambios = _cambios({"status": "preparing"}, decision="go", decision_reason="Encaja")
        assert cambios["status"] == "preparing"

    def test_el_go_sigue_exigiendo_motivo(self) -> None:
        with pytest.raises(reglas.PursuitValidationError, match="motivo"):
            _cambios({"status": "preparing", "decision": "go"})
