"""Escenarios de la oportunidad: del expediente a la cartera."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from db.database import connect
from db.repositories.documentos import TIPO_ACTA, DocumentosRepository
from scheduler.kpi_precompute import run_kpi_precompute
from services.normalization import normalize_company
from services.puntuaciones_acta import extraer_puntuaciones
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    exigir,
    mover,
    presentar,
    sembrar_adjudicacion,
    sembrar_documento,
)
from tests.relicitacion_comun import (
    CASOS,
    UNA_PRORROGA,
    sembrar_contratos_que_volvieron_a_salir,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _puntuar(sesion: Sesion, pid: int, criterio: str, puntuacion: int) -> dict:
    voto = {"criterio": criterio, "puntuacion": puntuacion, "motivo": "Referencia directa"}
    return exigir(sesion.put(f"/pursuits/{pid}/go-no-go", json=voto))


def test_cu05_cu06_cu07_oportunidad_ganada_de_punta_a_punta(client, api_db):
    """CU-05, CU-06, CU-07 — abrir, decidir con la matriz, preparar, presentar y ganar.

    El recorrido que da sentido al producto: un expediente se convierte en
    oportunidad, se puntúa, se decide GO, se prepara con tareas, se presenta, se
    gana y aparece en la cartera con su importe.
    """
    sembrar_licitacion("EXP-ESC-GANADA", "Migración a S/4HANA")
    sesion = abrir_sesion("ganadora@example.com", client)
    en = {"organization_id": sesion.organization_id}

    # CU-05 — abrir la oportunidad desde el expediente.
    oportunidad = abrir_oportunidad(sesion, "EXP-ESC-GANADA")
    pid = oportunidad["id"]
    assert (oportunidad["status"], oportunidad["decision"]) == ("identified", "pending")
    assert oportunidad["tender_title"] == "Migración a S/4HANA"

    # Abrirla dos veces no la duplica: la consola puede reintentar.
    repetida = sesion.post("/pursuits", json={"licitacion_id": "EXP-ESC-GANADA", **en})
    assert repetida.status_code in (200, 201, 409), repetida.text
    assert sesion.get("/pursuits", params=en).json()["total"] == 1

    # CU-06 — la matriz go/no-go: sin puntuar no recomienda; puntuada, sí.
    vacia = sesion.get(f"/pursuits/{pid}/go-no-go").json()
    assert (vacia["criterios_puntuados"], vacia["completa"]) == (0, False)
    for criterio in ("encaje", "capacidad", "competencia", "rentabilidad", "riesgo"):
        matriz = _puntuar(sesion, pid, criterio, 5)
    assert (matriz["completa"], matriz["total"], matriz["recomendacion"]) == (True, 5, "go")

    # Preparar la oferta sin decisión no se puede: la regla vive en el servidor.
    mover(sesion, pid, 409, status="preparing")
    # Un GO sin motivo tampoco.
    mover(sesion, pid, 422, decision="go")

    # Con GO y motivo, el atajo lleva de «identificada» a «preparando» de una vez.
    decidida = {"decision": "go", "decision_reason": "Encaje total"}
    assert mover(sesion, pid, status="preparing", **decidida)["status"] == "preparing"
    assert sesion.get(f"/pursuits/{pid}/go-no-go").json()["discrepa"] is False

    # CU-07 — tareas de la preparación.
    memoria = {"titulo": "Redactar memoria técnica", "vence": "2026-12-20"}
    tarea = exigir(sesion.post(f"/pursuits/{pid}/tasks", json=memoria), 201)
    assert tarea["estado"] == "pendiente"
    exigir(sesion.patch(f"/pursuits/{pid}/tasks/{tarea['id']}", json={"estado": "hecha"}))
    tareas = sesion.get(f"/pursuits/{pid}/tasks").json()
    assert {t["id"]: t["estado"] for t in tareas}[tarea["id"]] == "hecha"

    # Ganar sin haber presentado no se puede.
    mover(sesion, pid, 409, status="won", awarded_amount_eur=240_000)
    presentada = mover(sesion, pid, status="submitted", offer_price_eur=240_000)
    assert presentada["submitted_at"] is not None

    ganada = mover(sesion, pid, status="won", awarded_amount_eur=240_000)
    assert (ganada["status"], ganada["outcome"]) == ("won", "won")
    assert ganada["closed_at"] is not None

    # Un estado terminal no se reabre.
    mover(sesion, pid, 409, status="preparing")

    # El historial cuenta el recorrido entero, y el embudo lo refleja.
    assert len(sesion.get(f"/pursuits/{pid}").json()["events"]) >= 4
    metricas = sesion.get("/pursuits/metrics").json()
    assert (metricas["pursuits_identified"], metricas["pursuits_won"]) == (1, 1)
    assert metricas["awarded_amount_eur"] == 240_000

    # La ganada pasa sola a la cartera, con su importe.
    (contrato,) = sesion.get("/pursuits/cartera").json()
    assert (contrato["pursuit_id"], contrato["licitacion_id"]) == (pid, "EXP-ESC-GANADA")
    assert contrato["importe_adjudicado"] == 240_000


def test_cu08_cartera_fecha_de_fin_y_renovacion(client, api_db):
    """CU-08 — del contrato ganado a la oportunidad de su relicitación."""
    sembrar_contratos_que_volvieron_a_salir()
    run_kpi_precompute()
    sembrar_licitacion("EXP-ESC-CONTRATO", "Soporte SAP 2026", **UNA_PRORROGA)
    sembrar_licitacion("EXP-ESC-RELICITA", "Soporte SAP 2028")
    sesion = abrir_sesion("cartera@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-ESC-CONTRATO")["id"]
    presentar(sesion, pid)
    mover(sesion, pid, status="won", awarded_amount_eur=90_000)

    (contrato,) = sesion.get("/pursuits/cartera").json()
    assert contrato["renovacion_pursuit_id"] is None
    ruta = f"/pursuits/cartera/{contrato['id']}"

    # La fuente no publicó fin: se pone a mano y queda dicho de dónde sale.
    con_fin = exigir(sesion.patch(ruta, json={"fecha_fin": "2028-06-30"}))
    assert con_fin["fecha_fin_efectiva"].startswith("2028-06-30")
    assert con_fin["fecha_fin_origen"] == "manual"

    # Sin inicio publicado, una fecha puesta a mano no dice qué prórroga queda: no se estima.
    assert con_fin["relicitacion_desde"] is None
    with connect() as c:
        c.execute("UPDATE contratos_cartera SET fecha_inicio = '2026-07-01'")
    (contrato,) = sesion.get("/pursuits/cartera").json()
    assert (contrato["relicitacion_grupo"], contrato["relicitacion_n"]) == ("una", CASOS)
    assert "2029-04" <= contrato["relicitacion_desde"] < contrato["relicitacion_hasta"] < "2029-08"

    # Y la agenda pide prepararla tres meses antes de ese margen.
    (fila,) = exigir(sesion.get("/pursuits/agenda"))["items"]
    assert (fila["kind"], fila["due_kind"]) == ("contrato", "relicitacion")
    assert "2029-01" <= fila["due_date"] < "2029-03"

    resumen = sesion.get("/pursuits/cartera/resumen").json()
    assert (resumen["contratos_vivos"], resumen["importe_en_ejecucion_eur"]) == (1, 90_000)

    # El mismo expediente no es su propia relicitación.
    exigir(sesion.post(f"{ruta}/renovacion", json={"licitacion_id": "EXP-ESC-CONTRATO"}), 422)

    def en_el_radar() -> dict[str, int | None]:
        ranking = exigir(sesion.get("/analytics/scoring", params={"limit": 50}))
        return {o["id_externo"]: o["pursuit_id"] for o in ranking["opportunities"]}

    assert en_el_radar()["EXP-ESC-RELICITA"] is None

    relicita = {"licitacion_id": "EXP-ESC-RELICITA"}
    renovacion = sesion.post(f"{ruta}/renovacion", json=relicita)
    assert renovacion.status_code in (200, 201), renovacion.text
    assert renovacion.json()["creada"] is True
    nueva = renovacion.json()["renovacion_pursuit_id"]
    assert en_el_radar()["EXP-ESC-RELICITA"] == nueva

    # Prepararla otra vez devuelve la misma, no una segunda.
    otra_vez = sesion.post(f"{ruta}/renovacion", json=relicita)
    assert otra_vez.json() == {**renovacion.json(), "creada": False}

    abiertas = sesion.get("/pursuits").json()
    assert {p["id"]: p["licitacion_id"] for p in abiertas["items"]}[nueva] == "EXP-ESC-RELICITA"
    (contrato,) = sesion.get("/pursuits/cartera").json()
    assert contrato["renovacion_pursuit_id"] == nueva


def test_cu05_oportunidad_perdida_exige_motivo_y_alimenta_el_reparto(client, api_db):
    """CU-05 — perder exige decir por qué, y el motivo llega a las métricas."""
    sembrar_licitacion("EXP-ESC-PERDIDA", "Licencias y soporte")
    sesion = abrir_sesion("perdedora@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-ESC-PERDIDA")["id"]
    presentar(sesion, pid)

    mover(sesion, pid, 422, status="lost")
    assert sesion.get(f"/pursuits/{pid}").json()["status"] == "submitted"
    assert mover(sesion, pid, status="lost", outcome_reason_code="precio")["outcome"] == "lost"

    # Ya cerrada, el motivo se puede corregir pero no borrar.
    mover(sesion, pid, 422, outcome_reason_code=None)
    mover(sesion, pid, outcome_reason_code="solvencia")
    assert sesion.get(f"/pursuits/{pid}").json()["outcome_reason_code"] == "solvencia"

    metricas = sesion.get("/pursuits/metrics").json()
    assert (metricas["pursuits_lost"], metricas["win_rate"]) == (1, 0)
    assert sesion.get("/pursuits/cartera").json() == []


def test_cu06_no_go_cierra_la_oportunidad_sin_pasar_por_la_oferta(client, api_db):
    """CU-06 — un NO-GO no puede seguir hacia la oferta: solo se retira."""
    sembrar_licitacion("EXP-ESC-NOGO", "Obra civil con algo de software")
    sesion = abrir_sesion("descarta@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-ESC-NOGO")["id"]

    for criterio in ("encaje", "capacidad"):
        _puntuar(sesion, pid, criterio, 1)
    assert sesion.get(f"/pursuits/{pid}/go-no-go").json()["recomendacion"] == "no_go"

    # NO-GO y seguir preparando se contradicen.
    no_go = {"decision": "no_go", "decision_reason": "Fuera de foco"}
    mover(sesion, pid, 409, status="preparing", **no_go)

    retirada = mover(sesion, pid, status="withdrawn", outcome_reason_code="no_encaja", **no_go)
    assert (retirada["status"], retirada["outcome"]) == ("withdrawn", "cancelled")
    assert sesion.get(f"/pursuits/{pid}").json()["outcome_reason_code"] == "no_encaja"


def test_cu05_un_null_en_un_campo_de_estado_no_toca_nada(client, api_db):
    """CU-05 — ``null`` en estado, decisión o resultado es «no tocar», no un 500.

    Regresión: ``{"decision": null}`` sobre una oportunidad con motivo escrito
    pasaba las guardas y reventaba en el UPDATE (columna NOT NULL).
    """
    sembrar_licitacion("EXP-ESC-NULL", "Expediente cualquiera")
    sesion = abrir_sesion("nulos@example.com", client)
    pid = abrir_oportunidad(sesion, "EXP-ESC-NULL")["id"]
    mover(sesion, pid, decision_reason="Lo estamos mirando")

    for campo in ("decision", "status", "outcome"):
        mover(sesion, pid, **{campo: None})

    detalle = sesion.get(f"/pursuits/{pid}").json()
    assert (detalle["status"], detalle["decision"]) == ("identified", "pending")
    assert (detalle["outcome"], detalle["decision_reason"]) == ("pending", "Lo estamos mirando")


# El acta de la mesa del expediente de ``test_cu05_perdida_con_puntuaciones_del_acta``:
# la ganadora saca más en los dos criterios y pierde la nuestra, sobre todo en precio.
_GANADORA = "Ganadora SL"
_NUESTRA = "Nuestra Empresa SL"
_FILA_GANADORA = f"{_GANADORA} 33 65 98"
_FILA_NUESTRA = f"{_NUESTRA} 31 44,54 75,54"
_PAGINAS_ACTA = [
    "ACTA DE LA MESA DE CONTRATACIÓN\nLOTE 1. Servicio de soporte y mantenimiento\n"
    "Se reúne la mesa para valorar las ofertas admitidas.",
    "VALORACIÓN DE LOS CRITERIOS DE ADJUDICACIÓN\nLOTE 1\n"
    "Licitador Informe técnico (sobre 35 puntos) Oferta económica (sobre 65 puntos) Total\n"
    f"{_FILA_GANADORA}\n{_FILA_NUESTRA}\n"
    "La puntuación total máxima es de 100 puntos.",
]


def _lo_que_lee_el_modelo(documento_id: int) -> str:
    """El JSON que un modelo leería de la tabla de la página 2; las citas son filas del acta."""

    def fila(licitador: str, cita: str, tecnico: float, economica: float, total: float):
        return {
            "licitador": licitador,
            "criterios": [
                {"nombre": "Informe técnico", "puntos": tecnico, "maximo": 35},
                {"nombre": "Oferta económica", "puntos": economica, "maximo": 65},
            ],
            "total": total,
            "excluida": False,
            "cita": cita,
            "pagina": 2,
            "documento_id": documento_id,
        }

    filas = [
        fila(_GANADORA, _FILA_GANADORA, 33, 65, 98),
        fila(_NUESTRA, _FILA_NUESTRA, 31, 44.54, 75.54),
    ]
    return json.dumps({"lotes": [{"lote": "LOTE 1", "filas": filas}]})


def test_cu05_perdida_con_puntuaciones_del_acta(client, api_db):
    """CU-05 — perder con el acta delante: la nota frente a la ganadora y el motivo propuesto.

    El recorrido del post-mortem: la mesa publicó acta con puntuaciones, el job las
    lee (con el modelo sustituido por un doble cuyas citas son texto del acta), la
    ficha de la oportunidad enseña la tabla sin adivinar cuál es nuestra empresa, la
    persona la marca, la diferencia por criterio propone «precio» y el cierre como
    perdida lleva ese motivo.
    """
    expediente = "EXP-ESC-ACTA-PERDIDA"
    sembrar_licitacion(expediente, "Soporte y mantenimiento de aplicaciones")
    sembrar_adjudicacion(expediente, _GANADORA, importe_adjudicado=240_000.0)
    documento_id = sembrar_documento(expediente, tipo=TIPO_ACTA)
    DocumentosRepository().mark_extracted(
        documento_id, texto="\n".join(_PAGINAS_ACTA), sha256="acta-escenario", pages=_PAGINAS_ACTA
    )
    sesion = abrir_sesion("perdida-acta@example.com", client)
    pid = abrir_oportunidad(sesion, expediente)["id"]
    presentar(sesion, pid, offer_price_eur=250_000)

    def puntuaciones() -> dict:
        return sesion.get(f"/pursuits/{pid}").json()["adjudicacion"]["puntuaciones"]

    # Con el acta publicada y sin leer, la ficha lo dice en vez de callar.
    assert puntuaciones() == {"estado": "pendiente", "lotes": []}

    # El job: no descarga nada (ya está extraída) y el modelo devuelve la tabla.
    sin_novedad = {"attempted": 0, "extracted": 0, "error": 0, "sin_texto": 0}
    leido = _lo_que_lee_el_modelo(documento_id)
    with (
        patch("services.rag.fact_sheet.ensure_documents_ready", return_value=sin_novedad),
        patch("services.rag.fact_sheet._llamar_modelo", return_value=leido),
    ):
        assert extraer_puntuaciones(expediente, model="modelo-de-prueba") == "ok"

    assert puntuaciones()["estado"] == "ok"
    (lote,) = puntuaciones()["lotes"]
    assert lote["lote_numero"] == "1"
    # Por total descendente: la ganadora publicada primero, y sin fila propia que adivinar.
    assert [f["licitador"] for f in lote["filas"]] == [_GANADORA, _NUESTRA]
    assert (lote["fila_ganadora"], lote["ganadora_es_mayor_puntuacion"]) == (0, False)
    assert (lote["fila_propia"], lote["fila_propia_confirmada"]) == (None, False)
    assert (lote["diferencia"], lote["motivo_sugerido"]) == ([], None)

    # La persona marca su fila: llega la diferencia por criterio y el motivo propuesto.
    ref = {"lote_numero": "1", "licitador_normalizado": normalize_company(_NUESTRA)}
    confirmada = mover(sesion, pid, fila_acta=ref)["adjudicacion"]["puntuaciones"]
    assert confirmada == puntuaciones()
    (lote,) = confirmada["lotes"]
    assert lote["fila_propia_confirmada"] is True
    assert lote["filas"][lote["fila_propia"]]["licitador"] == _NUESTRA
    assert lote["motivo_sugerido"] == "precio"
    por_criterio = {d["criterio"]: d["diferencia"] for d in lote["diferencia"]}
    assert por_criterio == {"Informe técnico": -2, "Oferta económica": -20.46, None: -22.46}

    # El cierre como perdida con el motivo propuesto, y la tabla sigue en la ficha cerrada.
    perdida = mover(sesion, pid, status="lost", outcome_reason_code=lote["motivo_sugerido"])
    assert (perdida["status"], perdida["outcome"]) == ("lost", "lost")
    assert sesion.get(f"/pursuits/{pid}").json()["outcome_reason_code"] == "precio"
    assert puntuaciones()["lotes"][0]["fila_propia_confirmada"] is True
