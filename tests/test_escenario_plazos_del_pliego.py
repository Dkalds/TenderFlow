"""CU-42 — los plazos del pliego, en la agenda, en la campana y en el calendario."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from db.repositories.pursuits import PursuitRepository
from services.deadline_reminders import check_hitos_del_pliego
from services.plazos_pliego import hitos_del_pliego
from shared.dates import hoy_peninsular
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    exigir,
    hecho,
    insertar,
    mover,
    presentar,
    sembrar_adjudicacion,
    sembrar_documento,
    sembrar_ficha,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")


@pytest.fixture
def sesion(client, api_db) -> Sesion:
    return abrir_sesion("plazos@example.com", client)


def _plazo(documento: int, name: str, texto: str, fecha: date | None = None) -> dict[str, Any]:
    return hecho(documento, texto, 12, name=name, date_value=fecha.isoformat() if fecha else None)


def _hitos(sesion: Sesion) -> dict[str, dict[str, Any]]:
    """Las filas ``hito`` de la agenda, por su rótulo."""
    agenda = exigir(sesion.get("/pursuits/agenda"))
    return {i["hito"]["nombre"]: i for i in agenda["items"] if i["kind"] == "hito"}


def _calendario(sesion: Sesion) -> str:
    """El calendario suscrito, con las líneas largas ya unidas."""
    enlace = sesion.get("/exports/calendario/enlace").json()
    ics = sesion.client.get(enlace["path"])
    assert ics.status_code == 200, ics.text
    return str(ics.text.replace("\r\n ", ""))


def _avisos(campo: str = "aviso") -> list[str]:
    with connect() as c:
        filas = c.execute(
            "SELECT payload_json::jsonb ->> %s FROM domain_events "
            "WHERE event_type = 'plazo.recordatorio' ORDER BY id",
            (campo,),
        ).fetchall()
    return [str(f[0]) for f in filas]


def test_cu42_los_plazos_del_pliego_llegan_a_la_agenda_al_aviso_y_al_calendario(sesion):
    """CU-42 — leído, calculado y sin fecha se distinguen; solo avisa lo que tiene fecha."""
    hoy = hoy_peninsular()
    limite = hoy + timedelta(days=12)
    visita = hoy + timedelta(days=1)
    sembrar_licitacion(
        "EXP-PLAZOS",
        "Soporte SAP",
        fecha_limite=f"{limite.isoformat()}T10:00:00+00:00",
        fecha_publicacion=(hoy - timedelta(days=5)).isoformat(),
    )
    doc = sembrar_documento("EXP-PLAZOS")
    retirado = sembrar_documento(
        "EXP-PLAZOS", uri="https://placsp.example/retirado.pdf", retirado_at=datetime.now(UTC)
    )
    antes_del_fin = "Hasta 6 días naturales antes de la fecha límite de presentación de ofertas"
    plazos = [
        _plazo(doc, "Visita a las instalaciones", f"Visita el {visita:%d/%m/%Y}", visita),
        _plazo(doc, "Consultas", antes_del_fin),
        _plazo(doc, "Entrega de muestras", "En el lugar que indique el responsable"),
        _plazo(doc, "Garantía definitiva", "10 días hábiles desde el requerimiento"),
        _plazo(doc, "Presentación de ofertas", f"Hasta el {limite:%d/%m/%Y}", limite),
        _plazo(retirado, "Reunión informativa", f"El {visita:%d/%m/%Y}", visita),
    ]
    sembrar_ficha("EXP-PLAZOS", critical_deadlines=plazos)
    pursuit_id = abrir_oportunidad(sesion, "EXP-PLAZOS")["id"]

    # La agenda enseña los tres que piden algo hoy. Ni la garantía (no hay
    # oferta), ni la presentación (ya es la fecha de la oportunidad), ni lo que
    # solo está en un documento que el órgano retiró.
    hitos = _hitos(sesion)
    assert set(hitos) == {"Visita", "Fin de consultas", "Muestras o demostración"}

    leido = hitos["Visita"]
    assert (leido["due_date"], leido["banda"]) == (visita.isoformat(), "semana")
    assert leido["due_kind"] == "hito_pliego"
    assert leido["hito"]["origen_fecha"] == "leida"
    assert leido["hito"]["cita"]["page_number"] == 12
    assert leido["hito"]["expediente_pliego"] == "EXP-PLAZOS"

    calculado = hitos["Fin de consultas"]
    assert calculado["due_date"] == (limite - timedelta(days=6)).isoformat()
    assert calculado["hito"]["origen_fecha"] == "calculada"
    assert "6 días naturales antes del fin del plazo" in calculado["hito"]["explicacion"]

    # Sin fecha: el texto del pliego, en el tramo de su oportunidad.
    sin_fecha = hitos["Muestras o demostración"]
    assert (sin_fecha["due_date"], sin_fecha["urgencia"]) == (None, "sin_fecha")
    assert sin_fecha["banda"] == "mes"
    assert sin_fecha["hito"]["texto"] == "En el lugar que indique el responsable"

    # Recordatorio: a la persona que lleva la oportunidad, una vez por plazo.
    assert check_hitos_del_pliego() == 2
    assert _avisos() == [
        f"hito_visita-{visita.isoformat()}_1",
        f"hito_consultas-{calculado['due_date']}_7",
    ]
    assert _avisos("vence") == [visita.isoformat(), calculado["due_date"]]
    assert check_hitos_del_pliego() == 0

    # Calendario suscrito: los dos con fecha; el calculado lo dice en el título.
    ics = _calendario(sesion)
    assert "SUMMARY:Visita: Soporte SAP" in ics
    assert "SUMMARY:Fin de consultas (fecha calculada): Soporte SAP" in ics
    assert "Muestras" not in ics

    # Otra organización con la misma ficha a mano no ve nada: no es su oportunidad.
    ajena = abrir_sesion("ajena-plazos@example.com")
    assert _hitos(ajena) == {}
    assert "Visita" not in _calendario(ajena)

    # Con la oferta presentada cambian los que importan: lo de antes ya no pide
    # nada y aparece la garantía, sin fecha porque el requerimiento no consta.
    presentar(sesion, pursuit_id, offer_price_eur=200_000)
    presentada = _hitos(sesion)
    assert set(presentada) == {"Garantía definitiva"}
    garantia = presentada["Garantía definitiva"]
    assert (garantia["due_date"], garantia["banda"]) == (None, "en_resolucion")
    assert garantia["hito"]["texto"] == "10 días hábiles desde el requerimiento"

    # Y perdida, ninguno.
    mover(sesion, pursuit_id, status="lost", outcome_reason_code="precio")
    assert _hitos(sesion) == {}


@pytest.mark.parametrize("motivo", ["fecha-en-el-borde", "ficha-que-no-se-lee"])
def test_cu42_un_expediente_sin_calcular_no_deja_sin_aviso_a_otra_organizacion(
    sesion, monkeypatch, motivo
):
    """CU-42 — se recorren las oportunidades de todas las organizaciones en una pasada."""
    hoy = hoy_peninsular()
    visita = hoy + timedelta(days=1)
    otra = abrir_sesion("otra-plazos@example.com")
    borde = "9999-12-31" if motivo == "fecha-en-el-borde" else (hoy + timedelta(9)).isoformat()
    for quien, lic, limite, plazo in (
        (
            sesion,
            "EXP-BORDE",
            borde,
            ("Muestras", "10 días naturales desde la finalización del plazo de presentación"),
        ),
        (
            otra,
            "EXP-SANO",
            (hoy + timedelta(12)).isoformat(),
            ("Visita a las instalaciones", f"Visita el {visita:%d/%m/%Y}", visita),
        ),
    ):
        sembrar_licitacion(lic, "Servicio", fecha_limite=limite)
        doc = sembrar_documento(lic, uri=f"https://placsp.example/{lic}.pdf")
        sembrar_ficha(lic, critical_deadlines=[_plazo(doc, *plazo)])
        abrir_oportunidad(quien, lic)
    if motivo == "ficha-que-no-se-lee":

        def _falla_una(hechos, anclas, **kwargs):
            if anclas.presentacion == date.fromisoformat(borde):
                raise RuntimeError("no se sabe leer")
            return hitos_del_pliego(hechos, anclas, **kwargs)

        monkeypatch.setattr("services.plazos_pursuits.hitos_del_pliego", _falla_una)

    assert check_hitos_del_pliego() == 1
    assert _avisos() == [f"hito_visita-{visita.isoformat()}_1"]

    # Y la agenda de quien tiene ese expediente responde: el plazo, sin fecha.
    if motivo == "fecha-en-el-borde":
        [hito] = _hitos(sesion).values()
        assert hito["due_date"] is None
    else:
        assert _hitos(sesion) == {}


def test_cu42_ganada_la_garantia_se_cuenta_desde_la_adjudicacion(sesion):
    """CU-42 — recién ganado, lo del adjudicatario sigue en la agenda aunque la oferta se cerró."""
    hoy = hoy_peninsular()
    cerrado = (hoy - timedelta(days=60)).isoformat()
    sembrar_licitacion("EXP-GANADO", "Migración", fecha_limite=cerrado)
    doc = sembrar_documento("EXP-GANADO")
    garantia = _plazo(doc, "Garantía definitiva", "15 días naturales desde la adjudicación")
    sembrar_ficha("EXP-GANADO", critical_deadlines=[garantia])
    adjudicada = hoy - timedelta(days=3)
    sembrar_adjudicacion("EXP-GANADO", "NOSOTROS SL", fecha_adjudicacion=adjudicada.isoformat())
    pursuit_id = abrir_oportunidad(sesion, "EXP-GANADO")["id"]
    presentar(sesion, pursuit_id, offer_price_eur=200_000)
    mover(sesion, pursuit_id, status="won", awarded_amount_eur=200_000)

    [fila] = _hitos(sesion).values()
    assert fila["due_date"] == (adjudicada + timedelta(days=15)).isoformat()
    assert fila["hito"]["origen_fecha"] == "calculada"

    # Un contrato ganado hace meses ya no reclama la garantía.
    with connect() as c:
        c.execute(
            "UPDATE pursuits SET closed_at = %s WHERE id = %s",
            ((hoy - timedelta(days=90)).isoformat(), pursuit_id),
        )
    assert _hitos(sesion) == {}


@pytest.mark.parametrize(("sistema", "avisa"), [("sda", False), ("marco", True)])
def test_el_plazo_sin_hora_de_un_sda_no_pide_confirmar_el_vencimiento(sesion, sistema, avisa):
    """Pasada la primera fase se sigue entrando, y el aviso al irse caducaría la revisión hecha."""
    dia = (hoy_peninsular() + timedelta(days=5)).isoformat()
    sembrar_licitacion("EXP-SDA", "SDA", sistema_contratacion=sistema, fecha_limite=dia)
    pursuit_id = abrir_oportunidad(sesion, "EXP-SDA")["id"]
    avisos = exigir(sesion.get(f"/pursuits/{pursuit_id}/kit/control"))["avisos"]
    assert ("Confirma el vencimiento exacto en el anuncio." in avisos) is avisa


def test_cu36_en_un_sda_vivo_la_oportunidad_sigue_abierta(sesion):
    """CU-36 — con la primera fase pasada y empresas ya admitidas, aún se puede entrar."""
    hoy = hoy_peninsular()
    visita = hoy + timedelta(days=3)
    sembrar_licitacion(
        "EXP-SDA",
        "SDA de software",
        sistema_contratacion="sda",
        estado="ADJ",
        fecha_limite=(hoy - timedelta(days=90)).isoformat(),
        fecha_inicio=(hoy - timedelta(days=90)).isoformat(),
        duracion_valor=48,
        duracion_unidad="MON",
    )
    insertar(
        "watchlist_items",
        user_key="sda",
        user_id=sesion.user_id,
        id_externo="EXP-SDA",
        created_at="2026-09-01",
        organization_id=sesion.organization_id,
    )
    doc = sembrar_documento("EXP-SDA")
    # El de la primera fase se cuenta desde su plazo, que ya pasó: no queda pendiente.
    plazos = [
        _plazo(doc, "Visita", f"El {visita:%d/%m/%Y}", visita),
        _plazo(doc, "Consultas", "6 días naturales antes de la fecha límite de presentación"),
        _plazo(doc, "Garantía definitiva", "10 días naturales desde la adjudicación"),
    ]
    sembrar_ficha("EXP-SDA", critical_deadlines=plazos)
    sembrar_adjudicacion("EXP-SDA", "ADMITIDA SL", fecha_adjudicacion=hoy.isoformat())
    pursuit_id = abrir_oportunidad(sesion, "EXP-SDA")["id"]

    def de_la_agenda() -> tuple[Any, ...]:
        agenda = exigir(sesion.get("/pursuits/agenda"))["items"]
        [fila] = [i for i in agenda if i["kind"] == "pursuit"]
        return fila["banda"], fila["expediente_cerrado"], fila["adjudicatario"]

    def de_la_ficha() -> tuple[Any, ...]:
        ficha = exigir(sesion.get(f"/pursuits/{pursuit_id}"))
        return ficha["tender_deadline"], ficha["admite_empresas"], ficha["adjudicacion"]

    def control() -> dict[str, Any]:
        return exigir(sesion.get(f"/pursuits/{pursuit_id}/kit/control"))

    assert set(_hitos(sesion)) == {"Visita"}
    assert de_la_agenda() == ("sin_fecha", False, None)
    assert de_la_ficha() == (None, True, None)
    assert exigir(sesion.get("/pursuits", params={"plazo": "vencido"}))["total"] == 0
    assert "El plazo de presentación ha vencido." not in control()["bloqueos"]
    assert "Confirma el vencimiento exacto en el anuncio." not in control()["avisos"]
    assert "SUMMARY:Plazo:" not in _calendario(sesion)

    # Pedida la entrada, las que ya estaban siguen sin ser el resultado de esta: ni su
    # adjudicación pone fecha a la garantía.
    presentar(sesion, pursuit_id, offer_price_eur=200_000)
    assert de_la_agenda() == ("en_resolucion", False, None)
    assert de_la_ficha() == (None, True, None)
    assert _hitos(sesion)["Garantía definitiva"]["due_date"] is None
    huella = control()["huella"]
    mover(sesion, pursuit_id, status="lost", outcome_reason_code="precio")
    assert exigir(sesion.get(f"/pursuits/{pursuit_id}"))["recurso_adjudicacion"] is None
    assert _hitos(sesion) == {}
    [cierre] = exigir(sesion.get("/pursuits/direccion"))["retrospectiva"]
    assert cierre["adjudicatarios"] is None

    # Al acabar el sistema vuelve a constar su plazo: la oferta no ha cambiado por eso.
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fecha_fin = %s", ((hoy - timedelta(days=1)).isoformat(),)
        )
    assert de_la_ficha()[0] is not None
    assert control()["huella"] == huella


@pytest.mark.parametrize(
    ("tipos_anuncio", "ancla"),
    [("DOC_CD,DOC_CN", True), ("DOC_CN,DOC_PIN_RTL", False), (None, False)],
    ids=["con-anuncio", "con-previo", "sin-lista"],
)
def test_cu42_no_se_cuenta_desde_una_publicacion_que_no_es_la_del_anuncio(
    sesion, tipos_anuncio, ancla
):
    """CU-42 — ``fecha_publicacion`` solo ancla si es la del anuncio de licitación.

    Con un anuncio previo es la de meses antes, y sin la lista de anuncios puede
    ser la de la última actualización: el plazo saldría mal en los dos casos.
    """
    publicada = hoy_peninsular() - timedelta(days=2)
    sembrar_licitacion(
        "EXP-ANUNCIO",
        "Soporte",
        fecha_limite=(publicada + timedelta(days=32)).isoformat(),
        fecha_publicacion=publicada.isoformat(),
        tipos_anuncio=tipos_anuncio,
    )
    texto = "10 días naturales desde la publicación del anuncio"
    consultas = _plazo(sembrar_documento("EXP-ANUNCIO"), "Consultas", texto)
    sembrar_ficha("EXP-ANUNCIO", critical_deadlines=[consultas])
    pursuit_id = abrir_oportunidad(sesion, "EXP-ANUNCIO")["id"]

    esperada = (publicada + timedelta(days=10)).isoformat() if ancla else None
    [fila] = _hitos(sesion).values()
    assert fila["due_date"] == esperada
    # El panel de preguntas dice lo mismo que la agenda.
    preguntas = exigir(sesion.get(f"/pursuits/{pursuit_id}/preguntas"))
    assert preguntas["plazo"]["fecha"] == esperada


def test_cu42_avisos_y_calendario_recorren_todas_las_oportunidades(sesion, monkeypatch):
    """CU-42 — las oportunidades más antiguas también avisan, por muchas que haya detrás."""
    monkeypatch.setitem(PursuitRepository.hito_rows.__kwdefaults__, "limit", 1)
    visita = hoy_peninsular() + timedelta(days=1)
    expedientes = ("EXP-1", "EXP-2", "EXP-3")
    for exp in expedientes:
        sembrar_licitacion(exp, exp, fecha_limite=(visita + timedelta(days=20)).isoformat())
        plazo = _plazo(sembrar_documento(exp), "Visita", f"El {visita:%d/%m/%Y}", visita)
        sembrar_ficha(exp, critical_deadlines=[plazo])
        abrir_oportunidad(sesion, exp)

    assert check_hitos_del_pliego() == 3
    ics = _calendario(sesion)
    assert [exp for exp in expedientes if f"SUMMARY:Visita: {exp}" not in ics] == []


def test_cu42_la_republicacion_lee_el_pliego_del_expediente_original(sesion):
    """CU-42 — un anuncio TED sin pliegos propios usa los del original, y la cita lo dice."""
    hoy = hoy_peninsular()
    visita = hoy + timedelta(days=5)
    limite = (hoy + timedelta(days=20)).isoformat()
    sembrar_licitacion("EXP-ORIGINAL", "Soporte", fecha_limite=limite)
    sembrar_licitacion("TED-COPIA", "Soporte", fuente="ted", fecha_limite=limite)
    plazo = _plazo(sembrar_documento("EXP-ORIGINAL"), "Visita", f"El {visita:%d/%m/%Y}", visita)
    # Una ficha vieja con un plazo que ya no valida no tumba los demás.
    sembrar_ficha("EXP-ORIGINAL", critical_deadlines=[plazo, {"name": "roto"}])
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES ('TED-COPIA', 'EXP-ORIGINAL', 'expediente', 1.0, 'confirmed')"
        )
    abrir_oportunidad(sesion, "TED-COPIA")

    [fila] = _hitos(sesion).values()
    assert fila["licitacion_id"] == "TED-COPIA"
    assert fila["hito"]["expediente_pliego"] == "EXP-ORIGINAL"
