"""F5.6 — silenciar N días y «recordar en N días».

El criterio que importa es la **reaparición**: un descarte con fecha deja de
aplicar cuando vence, sin que nadie lo borre. Contra Postgres, porque el juicio
vive en SQL (``VIGENTE_SQL``).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import ValidationError

from api.routes.radar import RadarDismissalBody
from db import radar_dismissals
from db.database import connect_read
from services.deadline_reminders import check_radar_postponements
from tests.usuarios import crear_usuario


class TestContratoDelDescarte:
    """Lo que la ruta acepta y lo que rechaza, sin BD."""

    def test_descartar_es_el_default(self) -> None:
        body = RadarDismissalBody(id_externo="EXP-1")
        assert (body.accion, body.dias, body.desglose) == ("descartar", None, None)
        assert body.revisar_si is None and not body.equipo

    def test_silenciar_con_dias_y_desglose_es_valido(self) -> None:
        body = RadarDismissalBody(
            id_externo="EXP-1", accion="silenciar", dias=30, desglose={"afinidad": 12.5}
        )
        assert (body.dias, body.desglose) == (30, {"afinidad": 12.5})

    @pytest.mark.parametrize(
        ("campos", "motivo"),
        [
            # Sin `dias` escribiría un descarte permanente que el usuario cree temporal.
            ({"accion": "silenciar"}, "necesita `dias`"),
            ({"accion": "posponer"}, "necesita `dias`"),
            ({"accion": "descartar", "dias": 30}, "no aplica"),
            # Cero días nace vencido; un año es «descartar» con más pasos.
            ({"accion": "silenciar", "dias": 0}, "dias"),
            ({"accion": "silenciar", "dias": -1}, "dias"),
            ({"accion": "silenciar", "dias": 366}, "dias"),
            ({"accion": "archivar"}, "accion"),
            # El tope es el de `desglose_al_abrir` de la oportunidad.
            ({"desglose": {f"d{i}": 1.0 for i in range(21)}}, "desglose"),
            # Decidir por el equipo pide un motivo, y un aviso de revisión, un descarte.
            ({"equipo": True, "motivo": "   "}, "Justifica"),
            (
                {"equipo": True, "motivo": "Falta personal", "accion": "posponer", "dias": 7},
                "Solo un descarte",
            ),
            ({"accion": "silenciar", "dias": 3, "revisar_si": "plazo"}, "Solo un descarte"),
            ({"revisar_si": "otra"}, "revisar_si"),
        ],
    )
    def test_lo_que_rechaza(self, campos: dict[str, Any], motivo: str) -> None:
        with pytest.raises(ValidationError, match=motivo):
            RadarDismissalBody(id_externo="EXP-1", **campos)


def _iso(dias: int) -> str:
    return (datetime.now(UTC) + timedelta(days=dias)).isoformat()


@pytest.fixture
def ana(tmp_db: Any) -> int:
    return crear_usuario("ana@radar.test")


class TestVigenciaEnBaseDeDatos:
    def test_silenciado_vencido_reaparece(self, ana: int) -> None:
        """Deja de aplicar y ya está: re-silenciarlo lo vuelve a sacar, y manda la última fecha."""
        for dias, vigentes in ((30, ["EXP-1"]), (-1, []), (10, ["EXP-1"])):
            radar_dismissals.add("EXP-1", user_id=ana, hasta=_iso(dias), accion="silenciar")
            assert radar_dismissals.list_ids(user_id=ana) == vigentes
            # La fila sigue ahí: vencer es dejar de aplicar, no borrarse.
            with connect_read() as c:
                [filas] = c.execute(
                    "SELECT COUNT(*) FROM radar_dismissals WHERE user_id = %s AND id_externo = %s",
                    (ana, "EXP-1"),
                ).fetchone()
            assert filas == 1

    @pytest.mark.parametrize(
        ("dias", "accion", "queda"),
        [
            (30, "silenciar", "posponer"),
            # De definitiva a temporal no se pasa sin restaurar antes.
            (None, None, None),
        ],
        ids=["temporal", "definitivo"],
    )
    def test_el_score_del_primer_descarte_se_conserva(
        self, ana: int, dias: int | None, accion: str | None, queda: str | None
    ) -> None:
        """v93: el score que motivó la decisión no se reescribe."""
        hasta = _iso(dias) if dias else None
        radar_dismissals.add(
            "EXP-S", user_id=ana, score=81, banda="Caliente", hasta=hasta, accion=accion
        )
        radar_dismissals.add(
            "EXP-S", user_id=ana, score=12, banda="Descarte", hasta=_iso(5), accion="posponer"
        )
        [fila] = radar_dismissals.list_detalle(user_id=ana)
        assert (fila["score"], fila["banda"]) == (81, "Caliente")
        assert fila["accion"] == queda
        assert (fila["hasta"] is not None) is (queda is not None)

    def test_el_permanente_no_caduca_y_cada_usuario_ve_los_suyos(self, ana: int) -> None:
        luis = crear_usuario("luis@radar.test")
        radar_dismissals.add("EXP-A", user_id=ana)
        radar_dismissals.add("EXP-B", user_id=luis)
        assert radar_dismissals.list_ids(user_id=ana) == ["EXP-A"]
        assert radar_dismissals.list_ids(user_id=luis) == ["EXP-B"]


class TestRecordatorio:
    def test_solo_los_pospuestos_recien_vencidos(self, ana: int) -> None:
        for id_externo, dias, accion in (
            ("EXP-VENCE", -1, "posponer"),
            ("EXP-FUTURO", 5, "posponer"),
            # La ventana acota el histórico.
            ("EXP-VIEJO", -40, "posponer"),
            # Avisar de que ha vuelto es lo contrario de lo que pidió quien silenció.
            ("EXP-MUTE", -1, "silenciar"),
        ):
            radar_dismissals.add(
                id_externo, user_id=ana, hasta=_iso(dias), accion=accion, organization_id=7
            )
        [fila] = radar_dismissals.pospuestos_vencidos(desde_iso=_iso(-2))
        # Con la organización de la decisión, que es donde se avisa.
        assert (fila["id_externo"], fila["organization_id"]) == ("EXP-VENCE", 7)

    def test_sin_organizacion_no_se_avisa(self, ana: int) -> None:
        """La alerta sin ámbito no la vería nadie y además gastaría la clave única."""
        radar_dismissals.add("EXP-SIN-ORG", user_id=ana, hasta=_iso(-1), accion="posponer")
        assert check_radar_postponements() == 0
