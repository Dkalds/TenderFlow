"""Escenario de importar las ofertas pasadas de la empresa desde su Excel (CU-59)."""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta
from typing import Any

import openpyxl
import pytest

from db.database import connect, connect_read
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, crear_equipo, exigir, presentar

pytestmark = pytest.mark.usefixtures("kdf_barato")

_HISTORICO = "/pursuits/historico"
_CABECERAS = [
    "Nº de expediente",
    "Órgano de contratación",
    "Fecha presentación",
    "Fecha resultado",
    "Importe ofertado (€)",
    "Resultado",
    "Motivo",
]


def _leer(sesion: Sesion, contenido: bytes, oid: int, codigo: int = 200) -> Any:
    ruta = f"{_HISTORICO}/lectura"
    return exigir(
        sesion.client.post(
            f"/api/v1{ruta}", params={"organization_id": oid}, content=contenido, headers=sesion.cab
        ),
        codigo,
    )


def _con_sus_columnas(hoja: dict[str, Any], **extra: int) -> list[dict[str, Any]]:
    """Lo que hace la pantalla: cada celda, al dato de su columna."""
    columnas = hoja["columnas"] | extra
    return [
        {"n": fila["n"]}
        | {campo: fila["celdas"][i] for campo, i in columnas.items() if i < len(fila["celdas"])}
        for fila in hoja["filas"]
    ]


def _revisar(sesion: Sesion, oid: int, filas: list[dict[str, Any]], **cuerpo: Any) -> Any:
    return exigir(
        sesion.post(_HISTORICO, json={"organization_id": oid, "filas": filas} | cuerpo), 200
    )


def _situaciones(revision: dict[str, Any]) -> dict[int, str]:
    return {fila["n"]: fila["situacion"] for fila in revision["filas"]}


def _cuantos(tabla: str) -> int:
    with connect_read() as c:
        return int(c.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0])  # noqa: S608 -- tabla fija del test


def _xlsx(*filas: list[Any]) -> bytes:
    libro = openpyxl.Workbook()
    libro.active.append(["Ofertas de Ejemplo SL"])
    for fila in filas:
        libro.active.append(fila)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _adjudicar(licitacion_id: str, fecha: str, importe: float) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_adjudicacion, fecha_extraccion) VALUES (%s, 'Rival SA', %s, %s, '2026-09-01')",
            (licitacion_id, importe, fecha),
        )


def test_cu59_la_hoja_de_ofertas_pasadas_llena_direccion(client, api_db):
    """CU-59 — subir, revisar sin que se guarde nada, resolver lo dudoso e importar."""
    sembrar_licitacion("SU-12/2025", "Mantenimiento SAP", organo_contratacion="Ayuntamiento de Uno")
    sembrar_licitacion("7/2025", "Soporte", organo_contratacion="Diputación de Dos")
    sembrar_licitacion("007/2025", "Redes", organo_contratacion="Ayuntamiento de Tres")
    sembrar_licitacion("SERV-9", "Nube", organo_contratacion="Universidad de Cuatro")
    _adjudicar("7/2025", "2025-06-20", 90_000)
    duena = abrir_sesion("historico-duena@example.com", client, nombre="Ana")
    lectora = abrir_sesion("historico-lectora@example.com")
    oid = crear_equipo(duena, "Preventa de Ejemplo", viewer=lectora)
    en = {"organization_id": oid}
    de_antes = _cuantos("domain_events")

    fechas = (date(2025, 2, 3), date(2025, 4, 10))
    contenido = _xlsx(
        _CABECERAS,
        ["Exp. SU-12/2025", "Excmo. Ayuntamiento de Uno", *fechas, 100_000.5, "Ganada", None],
        ["7/2025", "Diputación de Dos", "01/05/2025", None, 95_000, "Perdida", "Precio alto"],
        ["SERV-9", None, "10/03/2025", "12/06/2025", 20_000, "Segundos", "Peor técnica"],
        ["NO-ESTA/1", "Ayuntamiento de Uno", "10/03/2025", "12/06/2025", 1, "Perdida", None],
    )
    hoja = _leer(duena, contenido, oid)
    assert hoja["cabeceras"] == _CABECERAS
    assert hoja["columnas"] == {
        "expediente": 0,
        "organo": 1,
        "fecha_presentacion": 2,
        "fecha_resultado": 3,
        "precio_ofertado": 4,
        "resultado": 5,
        "motivo": 6,
    }
    filas = _con_sus_columnas(hoja)

    # Un lector ni la lee ni la importa, y quien no es del equipo tampoco.
    _leer(lectora, contenido, oid, 403)
    assert lectora.post(_HISTORICO, json=en | {"filas": filas}).status_code == 403
    ajena = abrir_sesion("historico-ajena@example.com")
    assert ajena.post(_HISTORICO, json=en | {"filas": filas}).status_code == 403

    # La vista previa dice qué pasaría con cada fila y no guarda nada.
    previa = _revisar(duena, oid, filas)
    assert _situaciones(previa) == {3: "crear", 4: "crear", 5: "dato", 6: "sin_expediente"}
    assert previa["sin_reconocer"] == [{"texto": "Segundos", "filas": 1}]
    ganada, perdida, dudosa, falta = previa["filas"]
    assert ganada["expediente"]["licitacion_id"] == "SU-12/2025"
    # «7/2025» y «007/2025» son el mismo número: decide el órgano.
    assert perdida["expediente"]["titulo"] == "Soporte"
    assert perdida["fecha_cierre"] == "2025-06-20"
    assert "adjudicación publicada" in perdida["nota"]
    assert perdida["outcome_reason_code"] == "precio"
    assert "NO-ESTA/1" in falta["nota"]
    assert _cuantos("pursuits") == 0

    # Dice qué significa su palabra y confirma cuál es el expediente sin órgano.
    significan = {"Segundos": "perdida"}
    previa = _revisar(duena, oid, filas, resultados=significan)
    dudosa = previa["filas"][2]
    assert (dudosa["situacion"], dudosa["nota"]) == ("elegir", "La hoja no dice el órgano.")
    [candidato] = dudosa["candidatos"]
    filas[2]["licitacion_id"] = candidato["licitacion_id"]

    hecha = _revisar(duena, oid, filas, resultados=significan, confirmar=True)
    assert _situaciones(hecha) == {3: "creada", 4: "creada", 5: "creada", 6: "sin_expediente"}
    # Ni avisos, ni correos, ni webhooks, ni tareas: nada pasa por el outbox.
    assert (_cuantos("domain_events"), _cuantos("pursuit_tasks")) == (de_antes, 0)

    # Importar otra vez no duplica, ni pisa lo que el equipo cambie después.
    pid = hecha["filas"][1]["pursuit_id"]
    exigir(duena.patch(f"/pursuits/{pid}", params=en, json={"outcome_reason": "Fue la memoria"}))
    repetida = _revisar(duena, oid, filas, resultados=significan, confirmar=True)
    assert set(_situaciones(repetida).values()) == {"ya_existe", "sin_expediente"}
    assert repetida["filas"][1]["pursuit_id"] == pid
    assert exigir(duena.get(f"/pursuits/{pid}", params=en))["outcome_reason"] == "Fue la memoria"
    assert _cuantos("pursuits") == 3

    # Dirección cuenta cada una por el día en que se resolvió, no por hoy.
    def cuadro(desde: str, hasta: str) -> tuple[int, int, int]:
        ventana = {"period_from": f"{desde}T00:00:00Z", "period_to": f"{hasta}T00:00:00Z"}
        datos = exigir(duena.get("/pursuits/direccion", params=en | ventana))
        return datos["ganadas"], datos["perdidas"], datos["perdidas_sin_motivo"]

    assert cuadro("2025-04-01", "2025-05-01") == (1, 0, 0)
    assert cuadro("2025-06-01", "2025-07-01") == (0, 2, 0)
    assert cuadro("2026-01-01", "2099-01-01") == (0, 0, 0)
    with connect_read() as c:
        cerradas = c.execute(
            "SELECT status, LEFT(closed_at, 10), LEFT(submitted_at, 10), LEFT(identified_at, 10) "
            "FROM pursuits ORDER BY id"
        ).fetchall()
    assert [tuple(fila) for fila in cerradas] == [
        ("won", "2025-04-10", "2025-02-03", "2025-02-03"),
        ("lost", "2025-06-20", "2025-05-01", "2025-05-01"),
        ("lost", "2025-06-12", "2025-03-10", "2025-03-10"),
    ]

    # Y el equipo ve una importación, no tres altas.
    registro = exigir(duena.get(f"/organizations/{oid}/audit"))
    [entrada] = [e for e in registro["items"] if e["event_type"] == "pursuit.imported"]
    assert '"importadas": 3' in entrada["detail"]
    actividad = exigir(duena.get("/pursuits/actividad", params=en))
    assert [e["evento"] for e in actividad["items"]] == ["pursuit.updated"]


def test_cu59_importar_no_avisa_de_lo_que_ya_habia_pasado(client, api_db):
    """CU-59 — ni de la adjudicación ni del fin de un contrato que ya estaban al importar."""
    from db.repositories.pursuits import PursuitRepository
    from services.cartera import emitir_avisos_de_fin, sincronizar_cartera

    hoy = datetime.now(UTC).date()
    vence = hoy + timedelta(days=150)
    sembrar_licitacion("GANADA-1", "Mantenimiento", estado="ADJ", fecha_fin=vence.isoformat())
    for expediente in ("PRESENTADA-1", "PROPIA-1"):
        sembrar_licitacion(expediente, "Soporte", estado="ADJ")
        _adjudicar(expediente, "2026-10-01", 50_000)
    ana = abrir_sesion("historico-avisos@example.com", client)
    oid = ana.organization_id
    presentar(ana, abrir_oportunidad(ana, "PROPIA-1")["id"], offer_price_eur=40_000)
    organo = {"organo": "Ayuntamiento de Pruebas", "fecha_presentacion": "01/09/2026"}
    filas = [
        {"n": 2, "expediente": "GANADA-1", "resultado": "ganada", "fecha_resultado": "2/10/2026"}
        | organo,
        {"n": 3, "expediente": "PRESENTADA-1", "resultado": "presentada"} | organo,
        {"n": 4, "expediente": "PROPIA-1", "resultado": "perdida"} | organo,
    ]

    hecha = _revisar(ana, oid, filas, confirmar=True)

    assert _situaciones(hecha) == {2: "creada", 3: "creada", 4: "ya_existe"}
    assert "Ya hay adjudicación publicada" in hecha["filas"][1]["nota"]
    # La que el equipo abrió a mano sigue avisando; la importada, no.
    avisan = {fila["licitacion_id"] for fila in PursuitRepository().open_with_award_rows()}
    assert avisan == {"PROPIA-1"}
    # La ventana de seis meses ya estaba abierta ese día; la de tres, no.
    sincronizar_cartera(dry_run=False)
    assert emitir_avisos_de_fin(hoy) == 0
    assert emitir_avisos_de_fin(vence - timedelta(days=60)) == 1


def test_cu59_cada_lote_es_una_oferta_y_lo_dudoso_lo_decide_la_persona(client, api_db):
    """CU-59 — lotes, enlaces de Outvey y de PLACSP, repetidas y fechas imposibles."""
    evl = "https://contrataciondelestado.es/wps/poc?uri=deeplink:detalle_licitacion&idEvl=AbC123"
    sembrar_licitacion("LOTES-1", "Con lotes", url=evl)
    sembrar_licitacion("1/2024", "De Norte", organo_contratacion="Ayuntamiento de Norte")
    sembrar_licitacion("01/2024", "De Sur", organo_contratacion="Ayuntamiento de Sur")
    with connect() as c:
        c.execute(
            "INSERT INTO lotes (licitacion_id, numero, titulo, fecha_extraccion) VALUES "
            "('LOTES-1', '1', 'Uno', '2026-09-01'), ('LOTES-1', '2', 'Dos', '2026-09-01')"
        )
    ana = abrir_sesion("historico-lotes@example.com", client)
    perdida = {"resultado": "perdida", "fecha_presentacion": "1-9-26", "fecha_resultado": "2/10/26"}
    filas = [
        {"n": 2, "enlace": evl, "lote": "Lote 01"} | perdida,
        {"n": 3, "enlace": "https://app.test/detalle?lic=LOTES-1", "lote": "2"} | perdida,
        {"n": 4, "enlace": "LOTES-1", "lote": "L2"} | perdida,
        {"n": 5, "enlace": "LOTES-1", "lote": "7"} | perdida,
        {"n": 6, "expediente": "1/2024", "organo": "Ayuntamiento de Oeste"} | perdida,
        {"n": 7, "enlace": "LOTES-1"} | perdida | {"fecha_resultado": "31/02/2026"},
        {"n": 8, "enlace": "LOTES-1"} | perdida | {"fecha_resultado": "01/08/2026"},
        {"n": 9, "enlace": "LOTES-1"} | perdida | {"precio_ofertado": "12,345"},
    ]

    hecha = _revisar(ana, ana.organization_id, filas, confirmar=True)

    porque = {f["n"]: (f["situacion"], f["lote_numero"], f["nota"]) for f in hecha["filas"]}
    assert porque[2] == ("creada", "1", None)
    assert porque[3] == ("creada", "2", None)
    assert porque[4][:2] == ("repetida", "2")
    assert "fila 3" in porque[4][2]
    assert porque[5] == ("dato", None, "Ese expediente no tiene lote 7.")
    assert porque[6] == ("elegir", None, "Ninguno con ese número es de «Ayuntamiento de Oeste».")
    assert {c["titulo"] for c in hecha["filas"][4]["candidatos"]} == {"De Norte", "De Sur"}
    assert "no existe en el calendario" in porque[7][2]
    assert "anterior a la de presentación" in porque[8][2]
    assert "miles o decimales" in porque[9][2]
    assert _cuantos("pursuits") == 2
