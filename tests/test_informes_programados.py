"""Informes semanales por organización: contenido, programación, envío y baja."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from html import escape
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories import notification_preferences as prefs
from db.repositories import report_schedules
from db.repositories.organizations import OrganizationRepository
from db.users import deactivate_user
from observability.mailer import (
    Adjunto,
    Mensaje,
    ResultadoEnvio,
    _construir_mime,
    _normalizar,
    texto_desde_html,
)
from scheduler.jobs.informes_programados import TIPO_AVISO, _destinatarios, ejecutar
from services.informes import (
    DIAS_VENCIMIENTO,
    construir,
    render_html,
    render_pdf,
    vista_previa,
)
from shared.dates import hoy_peninsular
from shared.dto import ReportScheduleOut
from tests.escenarios import sembrar_licitacion
from tests.recorridos import exigir, insertar
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

AHORA = datetime(2026, 9, 14, 7, 30, tzinfo=UTC)  # lunes
_ANTES_DE_LA_VENTANA = "2026-07-01T00:00:00+00:00"


def _equipo(correo: str) -> tuple[int, int]:
    user_id = crear_usuario(correo)
    return user_id, int(OrganizationRepository().create_organization("Equipo", user_id)["id"])


@pytest.fixture
def equipo(tmp_db: object) -> tuple[int, int]:
    """``(user_id, organization_id)`` de la dueña de una organización."""
    return _equipo("jefa@example.test")


@pytest.fixture
def enviar() -> Iterator[MagicMock]:
    envio = ResultadoEnvio(ok=True, backend="console")
    with patch("observability.mailer.enviar", return_value=envio) as doble:
        yield doble


def _pursuit(
    equipo: tuple[int, int], id_externo: str = "INF-1", *, fecha_limite: Any = None, **campos: Any
) -> int:
    user_id, org_id = equipo
    sembrar_licitacion(id_externo, f"Expediente {id_externo}", fecha_limite=fecha_limite)
    fila = {
        "licitacion_id": id_externo,
        "organization_id": org_id,
        "responsible_user_id": user_id,
        "status": "preparing",
        "outcome": "pending",
        "identified_at": "2026-09-10T00:00:00+00:00",
        "created_at": "2026-09-01T00:00:00+00:00",
        "updated_at": "2026-09-01T00:00:00+00:00",
    }
    return insertar("pursuits", **fila | campos)


def _programar(org_id: int, **campos: Any) -> Any:
    lunes_a_las_siete = {"activo": True, "dia_semana": 0, "hora_utc": 7, "destinatarios": None}
    return report_schedules.guardar(org_id, **lunes_a_las_siete | campos)


def test_el_informe_cuenta_el_embudo_y_los_cierres(equipo: tuple[int, int]) -> None:
    ganada = {"status": "won", "outcome": "won"}
    perdida = {"status": "lost", "outcome": "lost"}
    _pursuit(equipo, "INF-1", status="preparing")
    _pursuit(equipo, "INF-2", status="qualifying")
    _pursuit(equipo, "INF-3", **ganada, closed_at="2026-09-12T00:00:00+00:00")
    _pursuit(equipo, "INF-4", **perdida, closed_at="2026-09-12T00:00:00+00:00")
    # Cerrada hace un mes: sin la ventana, saldría como ganada todas las semanas.
    _pursuit(
        equipo,
        "INF-5",
        **ganada,
        identified_at=_ANTES_DE_LA_VENTANA,
        closed_at="2026-08-01T00:00:00+00:00",
    )

    informe = construir(equipo[1], organizacion="ACME", ahora=AHORA)

    assert informe.abiertas == 2
    assert informe.abiertas_por_estado == {"preparing": 1, "qualifying": 1}
    assert (informe.ganadas, informe.perdidas, informe.nuevas) == (1, 1, 4)
    assert informe.vacio is False


def test_una_desierta_se_cuenta_aparte_y_no_como_perdida(equipo: tuple[int, int]) -> None:
    _pursuit(
        equipo,
        status="lost",
        outcome="lost",
        identified_at=_ANTES_DE_LA_VENTANA,
        closed_at="2026-09-11T00:00:00+00:00",
        outcome_reason_code="desierto_o_anulado",
    )

    informe = construir(equipo[1], organizacion="ACME", ahora=AHORA)
    assert (informe.perdidas, informe.desiertas) == (0, 1)
    # Una semana en la que solo pasó eso no es una semana vacía.
    assert informe.vacio is False
    assert "Desiertas o anuladas 1" in texto_desde_html(render_html(informe))


def test_un_cierre_fechado_en_el_pasado_sale_la_semana_en_que_se_registra(
    equipo: tuple[int, int],
) -> None:
    """Por su fecha no entraba en este informe, y el de entonces ya había salido."""
    from services.pursuits import update_pursuit
    from shared.dto import PursuitUpdate

    user_id, org_id = equipo
    pursuit_id = _pursuit(
        equipo,
        status="submitted",
        decision="go",
        decision_reason="Encaja",
        submitted_at="2026-09-11T10:00:00+00:00",
    )
    ahora = datetime.now(UTC)
    # Sin `status`, como cierra la tarjeta de adjudicación detectada.
    cierre = PursuitUpdate(
        outcome="lost",
        outcome_reason_code="precio",
        fecha_cierre=(ahora - timedelta(days=60)).date(),
        expected_version=1,
    )
    update_pursuit(user_id, pursuit_id, cierre, organization_id=org_id)

    semana = construir(org_id, organizacion="ACME", ahora=ahora + timedelta(days=1))
    siguiente = construir(org_id, organizacion="ACME", ahora=ahora + timedelta(days=8))
    assert (semana.perdidas, siguiente.perdidas) == (1, 0)


def test_el_informe_dice_como_va_el_anio_y_que_espera_resultado(equipo: tuple[int, int]) -> None:
    """CU-24: el correo y su vista previa, con las cifras de Dirección."""
    ganada = {"status": "won", "outcome": "won", "closed_at": "2026-03-02T00:00:00+00:00"}
    _pursuit(equipo, "ANI-1", **ganada, awarded_amount_eur=250_000)
    _pursuit(equipo, "ANI-2", **ganada)
    _pursuit(equipo, "ANI-3", status="submitted", fecha_limite="2026-08-01", offer_price_eur=100)
    OrganizationRepository().update_settings(
        equipo[1], {"objetivo_anual_eur": 1_000_000, "probabilidades_etapa": {"submitted": 50}}
    )

    texto = texto_desde_html(render_html(construir(equipo[1], ahora=AHORA)))

    assert "Así va 2026" in texto
    assert "Ganado 250.000 € · 25 % de 1.000.000 € · 1 ganada sin importe" in texto
    assert "Presentadas sin resultado 1" in texto
    # Con dos cierres, Dirección no dice en qué acabaría: el correo tampoco.
    assert "Acabarías en" not in texto
    for n in range(3):
        _pursuit(equipo, f"PER-{n}", status="lost", outcome="lost", closed_at=ganada["closed_at"])
    assert "Acabarías en 250.050 €" in texto_desde_html(
        render_html(construir(equipo[1], ahora=AHORA))
    )
    with patch("services.informes.construir", partial(construir, ahora=AHORA)):
        vista = vista_previa(*equipo)
    assert (vista.anio, vista.objetivo_eur, vista.ganado_anio_eur) == (2026, 1_000_000, 250_000)
    assert (vista.ganadas_sin_importe, vista.fin_previsto_eur) == (1, 250_050)


@pytest.mark.parametrize(
    ("ganado", "ganado_dice", "acabaria"),
    [
        (996_000, "99 % de 1.000.000 €", True),  # redondea al 100 %, y faltan 4.000 €
        (1_200_000, "120 % de 1.000.000 €", False),  # cumplido: lo que venga no cambia nada
    ],
)
def test_el_objetivo_solo_sale_cumplido_si_lo_esta(
    equipo: tuple[int, int], ganado: float, ganado_dice: str, acabaria: bool
) -> None:
    cerrada = {"closed_at": "2026-03-02T00:00:00+00:00"}
    _pursuit(equipo, "ANI-1", status="won", outcome="won", awarded_amount_eur=ganado, **cerrada)
    for n in range(4):
        _pursuit(equipo, f"PER-{n}", status="lost", outcome="lost", **cerrada)
    _pursuit(equipo, "ANI-2", status="submitted", fecha_limite="2026-08-01", offer_price_eur=1_000)
    OrganizationRepository().update_settings(equipo[1], {"objetivo_anual_eur": 1_000_000})

    texto = texto_desde_html(render_html(construir(equipo[1], ahora=AHORA)))

    assert ganado_dice in texto
    assert ("Acabarías en" in texto) is acabaria


def test_sin_nada_que_decir_del_anio_el_apartado_no_sale(equipo: tuple[int, int]) -> None:
    _pursuit(equipo)
    assert "Así va" not in render_html(construir(equipo[1], ahora=AHORA))


def test_el_informe_declara_universo_ventana_y_fecha_del_dato(equipo: tuple[int, int]) -> None:
    """ADR-014: cifras sin universo son cifras que alguien leerá mal."""
    _pursuit(equipo)

    informe = construir(equipo[1], organizacion="ACME", ahora=AHORA)
    assert str(equipo[1]) in informe.universo
    # Siete días completos, acabando ayer: así las ventanas son contiguas y no
    # se pierde lo que se cierre hoy por la tarde.
    assert informe.ventana.startswith("Del 2026-09-07 al 2026-09-13")
    assert informe.fecha_dato == "2026-09-14 07:30 UTC"

    html = render_html(informe, url_baja="https://x.test/baja")
    for trozo in (informe.universo, informe.ventana, informe.fecha_dato, "https://x.test/baja"):
        assert trozo in html
    # Sin píxel de seguimiento: no se mide quién abre el correo.
    assert "<img" not in html.lower()


@pytest.mark.parametrize("nombre", ["ACME", "Acme <b>negrita", 'Acme <img src="/etc/passwd"/>'])
def test_el_pdf_no_interpreta_el_nombre_de_la_organizacion_como_marcado(
    equipo: tuple[int, int], nombre: str
) -> None:
    """`Paragraph` de reportlab lee mini-XML, y un `<img src>` abre un fichero o una URL."""
    _pursuit(equipo)
    pdf = render_pdf(construir(equipo[1], organizacion=nombre, ahora=AHORA))
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 500


def test_solo_entran_los_vencimientos_del_horizonte_y_de_la_organizacion(
    equipo: tuple[int, int],
) -> None:
    dentro = (AHORA + timedelta(days=3)).date().isoformat()
    fuera = (AHORA + timedelta(days=DIAS_VENCIMIENTO + 5)).date().isoformat()
    _pursuit(equipo, "PLZ-1", fecha_limite=dentro)
    _pursuit(equipo, "PLZ-2", fecha_limite=fuera)
    _pursuit(_equipo("otra@example.test"), "PLZ-3", fecha_limite=dentro)

    informe = construir(equipo[1], ahora=AHORA)

    assert [(v.licitacion_id, v.dias) for v in informe.vencimientos] == [("PLZ-1", 3)]


@pytest.mark.parametrize(
    ("lista", "esperados"),
    [
        pytest.param(None, ["jefa@example.test"], id="administradores"),
        pytest.param(["buzon@acme.test", " "], ["buzon@acme.test"], id="lista-explicita"),
        # Estar en la lista no anula la baja de un miembro, y conserva su enlace.
        pytest.param(
            ["Jefa@Example.test", "apagado@example.test", "buzon@acme.test"],
            ["Jefa@Example.test", "buzon@acme.test"],
            id="lista-con-miembros",
        ),
    ],
)
def test_los_destinatarios_excluyen_a_quien_apago_el_informe(
    equipo: tuple[int, int], lista: list[str] | None, esperados: list[str]
) -> None:
    owner_id, org_id = equipo
    apagado_id = crear_usuario("apagado@example.test")
    OrganizationRepository().add_membership(org_id, apagado_id, "admin")
    prefs.guardar_varias(apagado_id, [(TIPO_AVISO, "email", "off", None)])

    destinos = _destinatarios({"organization_id": org_id, "destinatarios": lista})

    # Los correos que no son de una cuenta van sin `user_id`.
    assert destinos == [
        (owner_id if correo.lower() == "jefa@example.test" else None, correo)
        for correo in esperados
    ]


@pytest.mark.parametrize(
    "lista", [["buzon@example.test"], None], ids=["buzon-externo", "sin-lista"]
)
def test_sin_miembros_activos_no_se_envia_a_nadie(
    equipo: tuple[int, int], enviar: MagicMock, lista: list[str] | None
) -> None:
    _pursuit(equipo)
    _programar(equipo[1], destinatarios=lista)
    deactivate_user(equipo[0])

    resumen = ejecutar(AHORA)

    assert (resumen.sin_destinatarios, resumen.enviados) == (1, 0)
    enviar.assert_not_called()


def test_sin_oportunidades_no_se_envia_y_queda_en_ops_events(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    _programar(equipo[1])

    with patch("observability.ops_events.record_event") as evento:
        resumen = ejecutar(AHORA)

    assert (resumen.vacios, resumen.enviados) == (1, 0)
    enviar.assert_not_called()
    assert evento.call_args.args[0] == "informe_semanal_vacio"
    # La ventana queda sellada: sin esto se recalcularía en cada pasada.
    fila = report_schedules.get(equipo[1])
    assert fila is not None and fila["ultimo_estado"] == "vacio"


def test_se_envia_una_vez_por_ventana_con_el_pdf_adjunto(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    _pursuit(equipo)
    _programar(equipo[1], destinatarios=["a@b.test"])

    assert ejecutar(AHORA).enviados == 1
    (adjunto,) = enviar.call_args.args[0].adjuntos
    assert adjunto.filename.endswith(".pdf")
    assert adjunto.contenido.startswith(b"%PDF")
    assert adjunto.content_type == "application/pdf"

    # Sella con el instante que procesó la pasada, no con el reloj.
    fila = report_schedules.get(equipo[1])
    assert fila is not None
    sellado = datetime.fromisoformat(str(fila["ultimo_envio_at"]))
    assert (sellado if sellado.tzinfo else sellado.replace(tzinfo=UTC)) == AHORA

    # Otra pasada de la pipeline dentro de la misma ventana, y la semana siguiente.
    segunda = ejecutar(AHORA + timedelta(hours=4))
    assert (segunda.programadas, segunda.enviados) == (0, 0)
    assert enviar.call_count == 1
    ejecutar(AHORA + timedelta(days=7))
    assert enviar.call_count == 2


def test_sin_pdf_el_correo_sale_y_no_dice_que_lo_lleva(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    _pursuit(equipo)
    _programar(equipo[1], destinatarios=["a@b.test"])

    with patch("services.informes.render_pdf", side_effect=RuntimeError("sin fuentes")):
        assert ejecutar(AHORA).enviados == 1
    mensaje = enviar.call_args.args[0]
    assert mensaje.adjuntos == []
    assert "PDF adjunto" not in mensaje.html


@pytest.mark.parametrize(
    ("nombre", "sale"),
    [
        pytest.param("Equipo\r\nNorte", "Equipo Norte", id="varias-lineas"),
        pytest.param("Equipo ejemplo.test/a", "organización {id}", id="direccion-web"),
        # La organización personal de quien no puso su nombre.
        pytest.param("ana@empresa.example", "ana@empresa.example", id="correo"),
    ],
)
def test_el_nombre_de_la_organizacion_sale_en_una_linea_y_sin_direcciones_web(
    equipo: tuple[int, int], enviar: MagicMock, nombre: str, sale: str
) -> None:
    """El informe también se puede mandar a direcciones de fuera del equipo."""
    org_id = int(OrganizationRepository().create_organization(nombre, equipo[0])["id"])
    _pursuit((equipo[0], org_id))
    _programar(org_id, destinatarios=["fuera@otra.test"])

    assert ejecutar(AHORA).enviados == 1

    mensaje = enviar.call_args.args[0]
    sale = sale.format(id=org_id)
    assert mensaje.subject == f"Informe semanal de pipeline · {sale} · 2026-09-13"
    assert f"{sale} · del 7 al 13 de septiembre" in texto_desde_html(mensaje.html)


def test_un_fallo_del_proveedor_no_sella_la_ventana(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    """El mailer no lanza: devuelve ``ok=False``, y sellar dejaría la semana sin informe."""
    _pursuit(equipo)
    _programar(equipo[1])
    recuperado = enviar.return_value
    enviar.return_value = ResultadoEnvio(ok=False, backend="resend", motivo="502")

    resumen = ejecutar(AHORA)

    assert (resumen.enviados, resumen.fallidos) == (0, 1)
    fila = report_schedules.get(equipo[1])
    assert fila is not None
    assert fila["ultimo_envio_at"] is None

    enviar.return_value = recuperado
    assert ejecutar(AHORA + timedelta(hours=4)).enviados == 1


def test_si_no_sale_ningun_informe_el_paso_termina_en_error(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    """Sin poner la pasada en rojo (es ``advisory``) y con el reintento abierto."""
    from scheduler.pipeline_pasos import EnvioDeCorreoFallido, step_tier
    from scheduler.pipeline_pasos_impl import _run_informes_programados

    ahora = datetime.now(UTC)
    _pursuit(equipo)
    _programar(equipo[1], dia_semana=ahora.weekday(), hora_utc=ahora.hour)
    enviar.side_effect = RuntimeError("ESP caído")

    with pytest.raises(EnvioDeCorreoFallido, match="informes semanales"):
        _run_informes_programados()
    assert step_tier("informes_programados") == "advisory"
    enviar.assert_called_once()
    fila = report_schedules.get(equipo[1])
    assert fila is not None
    assert fila["ultimo_envio_at"] is None, "la ventana quedó sellada: no habrá reintento"


def test_un_informe_que_no_se_construye_no_se_achaca_al_correo(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    from scheduler.pipeline_pasos import EnvioDeCorreoFallido
    from scheduler.pipeline_pasos_impl import _run_informes_programados

    ahora = datetime.now(UTC)
    _programar(equipo[1], dia_semana=ahora.weekday(), hora_utc=ahora.hour)

    with (
        patch("services.informes.construir", side_effect=ValueError("consulta rota")),
        pytest.raises(EnvioDeCorreoFallido, match="1 al prepararse, sin llegar a enviarse"),
    ):
        _run_informes_programados()
    enviar.assert_not_called()


@pytest.mark.parametrize(
    ("programacion", "cuando", "entra"),
    [
        pytest.param({"activo": False}, AHORA, False, id="apagada"),
        pytest.param({"dia_semana": 2}, AHORA, False, id="otro-dia"),
        pytest.param({"hora_utc": 20}, AHORA, False, id="antes-de-la-hora"),
        # La ventana dura 24 horas: la de las 20:00 sigue abierta de madrugada.
        pytest.param(
            {"hora_utc": 20}, datetime(2026, 9, 15, 3, tzinfo=UTC), True, id="de-madrugada"
        ),
        pytest.param({"hora_utc": 20}, datetime(2026, 9, 15, 21, tzinfo=UTC), False, id="cerrada"),
    ],
)
def test_solo_esta_pendiente_dentro_de_su_ventana(
    equipo: tuple[int, int], programacion: dict[str, Any], cuando: datetime, entra: bool
) -> None:
    _programar(equipo[1], **programacion)
    pendientes = [f["organization_id"] for f in report_schedules.pendientes(cuando)]
    assert pendientes == ([equipo[1]] if entra else [])


def test_cambiar_la_programacion_no_reenvia_lo_ya_enviado(equipo: tuple[int, int]) -> None:
    fila = _programar(equipo[1])
    report_schedules.marcar_envio(int(fila["id"]), estado="enviado:1/1")

    _programar(equipo[1], hora_utc=8)

    despues = report_schedules.get(equipo[1])
    assert despues is not None and despues["ultimo_envio_at"] is not None
    assert report_schedules.pendientes(AHORA.replace(hour=9)) == []


@pytest.mark.parametrize(
    ("dia", "hora", "esperado"),
    [
        (0, 7, datetime(2026, 9, 14, 7, tzinfo=UTC)),
        # Lunes 07:30 y programado a las 20:00: todavía la de la semana pasada.
        (0, 20, datetime(2026, 9, 7, 20, tzinfo=UTC)),
        (1, 7, datetime(2026, 9, 8, 7, tzinfo=UTC)),
    ],
)
def test_inicio_de_ventana(dia: int, hora: int, esperado: datetime) -> None:
    assert report_schedules.inicio_de_ventana(AHORA, dia_semana=dia, hora_utc=hora) == esperado


def _preparar(**campos: Any) -> Any:
    from config import settings

    return _normalizar(Mensaje(to="a@b.test", subject="s", **campos), settings)


def test_el_mime_pone_el_adjunto_fuera_de_las_alternativas() -> None:
    """Como tres hermanos de un `mixed`, el cliente enseña el texto plano y el HTML."""
    adjuntos = [Adjunto("informe.pdf", b"%PDF-1.4")]
    msg = _construir_mime(_preparar(html="<p>hola</p>", adjuntos=adjuntos))

    assert msg.get_content_type() == "multipart/mixed"
    tipos = [p.get_content_type() for p in msg.get_payload()]
    assert tipos == ["multipart/alternative", "application/pdf"]
    alternativas = [p.get_content_type() for p in msg.get_payload()[0].get_payload()]
    assert alternativas == ["text/plain", "text/html"]


def test_sin_adjuntos_el_correo_es_un_alternative() -> None:
    msg = _construir_mime(_preparar(html="<p>hola</p>"))
    assert msg.get_content_type() == "multipart/alternative"


def test_un_adjunto_vacio_o_sin_nombre_no_viaja() -> None:
    """El ESP lo rechaza con un 422 que tumbaría el correo entero."""
    vacios = [Adjunto("vacio.pdf", b""), Adjunto("  ", b"%PDF")]
    assert _preparar(text="hola", adjuntos=vacios).adjuntos == []


def test_el_paso_es_advisory_y_va_despues_de_los_digests() -> None:
    from scheduler.pipeline_runs import CANONICAL_STEPS, STEP_TIER

    assert STEP_TIER["informes_programados"] == "advisory"
    assert CANONICAL_STEPS.index("informes_programados") > CANONICAL_STEPS.index("digests")


@pytest.fixture
def ruta(client: Any, equipo: tuple[int, int]) -> Iterator[tuple[Any, str]]:
    """El cliente autenticado como la dueña y la URL de su programación."""
    with autenticado_como(principal_de_sesion(equipo[0], email="jefa@example.test")):
        yield client, f"/api/v1/organizations/{equipo[1]}/report-schedule"


def test_la_programacion_se_lee_se_guarda_y_se_relee(
    ruta: tuple[Any, str], equipo: tuple[int, int]
) -> None:
    cliente, url = ruta
    por_defecto = exigir(cliente.get(url))
    assert por_defecto["activo"] is False
    assert (por_defecto["dia_semana"], por_defecto["hora_utc"]) == (0, 7)
    assert por_defecto["organization_id"] == equipo[1]

    # `example.com`: `EmailStr` rechaza los TLD reservados.
    destinatarios = ["comite@example.com"]
    nueva = {"activo": True, "dia_semana": 2, "hora_utc": 9, "destinatarios": destinatarios}
    assert exigir(cliente.put(url, json=nueva))["activo"] is True

    releida = exigir(cliente.get(url))
    assert {campo: releida[campo] for campo in nueva} == nueva
    # Las columnas internas del repositorio (`id`, `created_at`…) no salen.
    assert set(releida) == set(ReportScheduleOut.model_fields)


def test_la_vista_previa_cuenta_lo_que_saldria_ahora_y_no_envia(
    ruta: tuple[Any, str], equipo: tuple[int, int], enviar: MagicMock
) -> None:
    cliente, url = ruta
    assert exigir(cliente.get(f"{url}/vista-previa"))["vacio"] is True

    dentro = hoy_peninsular() + timedelta(days=3)
    _pursuit(equipo, "INF-CERCA", fecha_limite=dentro)
    _pursuit(equipo, "INF-LEJOS", fecha_limite=dentro + timedelta(days=30))
    vista = exigir(cliente.get(f"{url}/vista-previa"))
    assert (vista["abiertas"], vista["vencen"], vista["vacio"]) == (2, 1, False)
    # Mirarlo no lo manda ni lo da por enviado.
    enviar.assert_not_called()
    assert exigir(cliente.get(url))["ultimo_envio_at"] is None


def test_la_vista_previa_es_de_quien_administra(client: Any, equipo: tuple[int, int]) -> None:
    miembro = crear_usuario("miembro@example.test")
    OrganizationRepository().add_membership(equipo[1], miembro, "member")
    with autenticado_como(principal_de_sesion(miembro, email="miembro@example.test")):
        url = f"/api/v1/organizations/{equipo[1]}/report-schedule/vista-previa"
        exigir(client.get(url), 403)


def test_un_campo_inventado_en_el_put_es_un_422(ruta: tuple[Any, str]) -> None:
    cliente, url = ruta
    cuerpo = {"activo": True, "dia_semana": 0, "hora_utc": 7, "inventado": 1}
    exigir(cliente.put(url, json=cuerpo), 422)


def test_el_enlace_de_baja_del_correo_es_del_informe_y_no_de_la_watchlist(
    equipo: tuple[int, int], enviar: MagicMock
) -> None:
    """La baja de los digests pausa todas las reglas de alerta y no apaga el informe."""
    _pursuit(equipo)
    _programar(equipo[1])

    with patch("services.app_urls.frontend_base_url", return_value="https://app.example.test"):
        ejecutar(AHORA)

    mensaje = enviar.call_args.args[0]
    url = mensaje.unsubscribe_url
    assert url is not None
    assert url.startswith("https://app.example.test/")
    assert "/api/v1/notifications/baja" in url
    assert "tipo=informe_semanal" in url
    assert "watchlist" not in url
    # El mismo enlace en el pie del HTML, no solo en la cabecera.
    assert escape(url, quote=False) in mensaje.html


def _pulsar_baja(user_id: int, tipo: str, *, firmado_para: str) -> bool:
    from api.routes.notifications import _apagar_por_enlace
    from services.email_digest import token_de_baja_de_tipo

    token = token_de_baja_de_tipo(user_id, firmado_para)
    assert token is not None
    return _apagar_por_enlace(user_id, tipo, token)


def test_la_baja_apaga_el_informe_global_y_por_organizacion_y_nada_mas(
    equipo: tuple[int, int],
) -> None:
    """``resolver`` prefiere la fila de la organización: apagar solo la global no bastaba."""
    user_id, org_id = equipo

    def _informe(organization_id: int | None = None) -> str:
        return prefs.resolver(
            user_id, tipo=TIPO_AVISO, canal="email", organization_id=organization_id
        )

    prefs.guardar_varias(user_id, [(TIPO_AVISO, "email", "daily", org_id)])
    assert _informe(org_id) == "daily"

    assert _pulsar_baja(user_id, TIPO_AVISO, firmado_para=TIPO_AVISO)

    assert (_informe(), _informe(org_id)) == ("off", "off")
    assert prefs.resolver(user_id, tipo="watchlist_match", canal="email") != "off"


@pytest.mark.parametrize(
    ("tipo", "firmado_para"),
    [(TIPO_AVISO, "watchlist_match"), ("tipo_inventado", "tipo_inventado")],
    ids=["firma-de-otro-tipo", "tipo-fuera-del-catalogo"],
)
def test_la_baja_rechaza(equipo: tuple[int, int], tipo: str, firmado_para: str) -> None:
    assert not _pulsar_baja(equipo[0], tipo, firmado_para=firmado_para)
