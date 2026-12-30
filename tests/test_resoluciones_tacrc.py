"""Tests de resoluciones TACRC (Fase 5.3, RFC 20260611-1)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests

from config import settings
from config.settings import Settings
from scraper.connectors import tacrc
from scraper.connectors.tacrc import _fecha_iso, _sentido, parse_index, run
from services.resoluciones import Resolucion, link_unlinked, resoluciones, upsert_resoluciones
from tests.empresas_comun import filas
from tests.escenarios import sembrar_licitacion

_INDEX_HTML = """
<html><body><table>
  <tr>
    <td><a href="/docs/res_0123_2026.pdf">Resolución nº 123/2026</a></td>
    <td>Recurso nº 99/2026 — Expediente: EXP-2026-42 — 15/03/2026 —
        Estimado. Anula la adjudicación y retrotrae actuaciones.</td>
  </tr>
  <tr>
    <td><a href="/docs/res_0124_2026.pdf">Resolución nº 124/2026</a></td>
    <td>Recurso nº 101/2026 — 2026-03-16 — Desestimado.</td>
  </tr>
  <tr>
    <td><a href="/otra-cosa">Nota informativa sin número</a></td>
    <td>Texto irrelevante</td>
  </tr>
</table></body></html>
"""

_URL_PLENO = (
    "https://www.hacienda.gob.es/es-ES/Areas%20Tematicas/Contratacion/"
    "TACRC/Paginas/Resoluciones-Pleno.aspx"
)


# Parser del índice HTML


def test_parse_index_extrae_metadatos():
    items = parse_index(_INDEX_HTML, base_url="https://tribunal.example/index.html")

    assert len(items) == 2
    por_numero = {r.numero_resolucion: r for r in items}
    res = por_numero["123/2026"]
    assert res.numero_recurso == "99/2026"
    assert res.fecha == "2026-03-15"
    assert res.expediente == "EXP-2026-42"
    assert res.sentido == "estimado"
    assert res.url_pdf == "https://tribunal.example/docs/res_0123_2026.pdf"
    assert por_numero["124/2026"].sentido == "desestimado"
    assert por_numero["124/2026"].fecha == "2026-03-16"


def test_parse_index_patron_pdf_real_hacienda():
    """El nombre real de los PDFs: "Recurso NNNN-AAAA (Res NNNN) DD-MM-AAAA.pdf"."""
    html = """
    <html><body><ul>
      <li><a href="https://www.hacienda.gob.es/TACRC/Resoluciones/A%C3%B1o%202025/Recurso%201443-2025%20(Res%201782)%2004-12-2025.pdf">
        Recurso 1443-2025 (Res 1782) 04-12-2025</a></li>
    </ul></body></html>
    """
    (res,) = parse_index(html)

    assert (res.numero_resolucion, res.numero_recurso, res.fecha) == (
        "1782/2025",
        "1443/2025",
        "2025-12-04",
    )
    assert res.url_pdf.endswith(".pdf")


@pytest.mark.parametrize("html", ["", "<html><body><p>nada</p></body></html>"])
def test_parse_index_vacio_o_sin_enlaces(html: str) -> None:
    assert parse_index(html) == []


@pytest.mark.parametrize(
    ("texto", "sentido"),
    [
        ("El tribunal acuerda DESESTIMAR el recurso", "desestimado"),
        ("Estimar parcialmente", "estimado"),
        ("Inadmisión por extemporáneo", "inadmitido"),
        ("texto neutro", None),
    ],
)
def test_sentido(texto: str, sentido: str | None) -> None:
    assert _sentido(texto) == sentido


@pytest.mark.parametrize(("texto", "fecha"), [("a 5/3/2026", "2026-03-05"), ("sin fecha", None)])
def test_fecha_iso(texto: str, fecha: str | None) -> None:
    assert _fecha_iso(texto) == fecha


# Persistencia + vinculación + evento recurso


def _resolucion(**campos: Any) -> Resolucion:
    base = {
        "numero_resolucion": "123/2026",
        "numero_recurso": "99/2026",
        "fecha": "2026-03-15",
        "expediente": "EXP-2026-42",
        "organo": "Departament de Salut",
        "sentido": "estimado",
        "url_pdf": "https://tribunal.example/res123.pdf",
    }
    return Resolucion(**{**base, **campos})


@pytest.fixture()
def recurrida(db) -> None:
    sembrar_licitacion(
        "EXP-2026-42", "Contrato recurrido", organo_contratacion="DEPARTAMENT DE SALUT"
    )


def test_upsert_resoluciones_es_idempotente(db):
    assert upsert_resoluciones([_resolucion()]) == (1, 0)
    assert upsert_resoluciones([_resolucion()]) == (0, 1)
    assert filas("SELECT COUNT(*) FROM resoluciones_recurso") == [(1,)]


def test_link_estimado_genera_evento_recurso(recurrida):
    upsert_resoluciones([_resolucion()])

    assert link_unlinked() == {"vinculadas": 1, "eventos": 1}

    (vinculada,) = resoluciones(licitacion_id="EXP-2026-42")
    assert vinculada["numero_resolucion"] == "123/2026"
    ((tipo, fecha, detalle),) = filas(
        "SELECT tipo, fecha, detalle FROM contrato_eventos WHERE licitacion_id = 'EXP-2026-42'"
    )
    assert (tipo, fecha) == ("recurso", "2026-03-15")
    assert "123/2026" in detalle

    # Re-vincular no duplica el evento
    assert link_unlinked() == {"vinculadas": 0, "eventos": 0}


def test_link_desestimado_no_genera_evento(recurrida):
    upsert_resoluciones([_resolucion(sentido="desestimado")])

    assert link_unlinked() == {"vinculadas": 1, "eventos": 0}


def test_link_sin_match_conserva_resolucion(db):
    upsert_resoluciones([_resolucion(expediente="NO-EXISTE")])

    assert link_unlinked()["vinculadas"] == 0
    (suelta,) = resoluciones()  # feed de jurisprudencia
    assert suelta["licitacion_id"] is None


def test_la_reingesta_no_resella_la_llegada_y_la_vinculacion_se_marca(db, recurrida):
    """v186: novedades decide por ``COALESCE(vinculada_en, llegada_en)``. La
    reingesta no puede mover ``llegada_en`` (cada pasada la haría novedad otra
    vez), y enlazarla —por el vinculador o por una reingesta que ya trae el
    vínculo— tiene que dejar ``vinculada_en``."""
    enero = datetime(2026, 1, 1, tzinfo=UTC)
    estado = (
        "SELECT numero_resolucion, llegada_en, vinculada_en IS NOT NULL "
        "FROM resoluciones_recurso ORDER BY numero_resolucion"
    )
    otra = _resolucion(numero_resolucion="124/2026", expediente="NO-EXISTE")
    upsert_resoluciones([_resolucion(), otra])
    with db.connect() as c:
        c.execute("UPDATE resoluciones_recurso SET llegada_en = %s", (enero,))

    upsert_resoluciones([_resolucion()])
    assert filas(estado) == [("123/2026", enero, False), ("124/2026", enero, False)]

    assert link_unlinked()["vinculadas"] == 1
    upsert_resoluciones([_resolucion(numero_resolucion="124/2026", licitacion_id="EXP-2026-42")])
    assert filas(estado) == [("123/2026", enero, True), ("124/2026", enero, True)]


def test_upsert_por_lotes_cuenta_bien_y_no_pisa_la_vinculacion(db):
    sembrar_licitacion("EXP-L", "x")
    assert upsert_resoluciones([_resolucion(), _resolucion(numero_resolucion="124/2026")]) == (2, 0)
    with db.connect() as c:
        c.execute(
            "UPDATE resoluciones_recurso SET licitacion_id = 'EXP-L' "
            "WHERE numero_resolucion = '123/2026'"
        )

    assert upsert_resoluciones(
        [_resolucion(sentido="desestimado"), _resolucion(numero_resolucion="125/2026")]
    ) == (1, 1)

    guardadas = {r["numero_resolucion"]: r for r in resoluciones()}
    assert guardadas["123/2026"]["licitacion_id"] == "EXP-L"
    assert guardadas["123/2026"]["sentido"] == "desestimado"
    assert set(guardadas) == {"123/2026", "124/2026", "125/2026"}


def test_run_ingesta_completa_con_cursor(db, monkeypatch):
    monkeypatch.setattr(tacrc, "fetch_index", lambda url=None, session=None: _INDEX_HTML)

    stats = run()

    assert (stats["fetched"], stats["nuevas"], stats["errores"]) == (2, 2, 0)
    assert db.get_cursor("tacrc")["last_seen_updated"] == "2026-03-16"
    # Segunda pasada: idempotente, sin nuevas
    assert run()["nuevas"] == 0


def test_run_fetch_roto_va_a_dlq_sin_avanzar_cursor(db, monkeypatch):
    monkeypatch.setattr(tacrc, "fetch_index", MagicMock(side_effect=RuntimeError("índice caído")))

    stats = run()

    assert stats["errores"] == 1
    assert db.get_cursor("tacrc") is None
    assert ("fetch",) in filas("SELECT scope FROM failed_extractions WHERE fuente = 'tacrc'")


def test_api_resoluciones_filtra_por_sentido(client, auth):
    upsert_resoluciones(
        [_resolucion(), _resolucion(numero_resolucion="124/2026", sentido="desestimado")]
    )

    def pedir(sentido: str) -> Any:
        return client.get("/api/v1/resoluciones", params={"sentido": sentido}, headers=auth)

    resp = pedir("estimado")
    assert resp.status_code == 200
    assert [r["numero_resolucion"] for r in resp.json()["items"]] == ["123/2026"]
    assert pedir("inventado").status_code == 422


# Índice completo: la biblioteca de resoluciones, año a año
#
# Los nombres de fichero son **reales**: los de PDFs publicados en
# hacienda.gob.es bajo `/tacrc/resoluciones/año AAAA/`. El sobre JSON es el
# formato documentado de la API REST de SharePoint, en sus dos formas. Que el
# servidor del ministerio la sirva a un visitante anónimo NO se ha podido
# comprobar: `--check` es lo primero que hay que correr al encenderlo.

_NOMBRES_REALES = {
    2016: [
        "Recursos 1036, 1037 y 1038-2016 AST 65, 66 y 67-2016 (Res 1048) 16-12-2016.pdf",
    ],
    2020: ["recurso 0209-2020 (res 507) 02-04-2020.pdf"],
    2023: [
        "recurso 0339-2023 val 74-2023 (res 468) 20-04-2023.pdf",
        "recurso 1131-2023 mu 83-2023 (res 1411) 27-10-2023.pdf",
    ],
    2025: ["recurso 1745-2025 (res 1758) 04-12-2025.pdf"],
}


def _ficheros(anio: int) -> list[dict[str, str]]:
    return [
        {
            "Name": nombre,
            "ServerRelativeUrl": f"/tacrc/resoluciones/año {anio}/{nombre}",
            "TimeLastModified": f"{anio}-12-31T10:00:00Z",
        }
        for nombre in _NOMBRES_REALES.get(anio, [])
    ]


_URL_ANIO = (
    "https://www.hacienda.gob.es/tacrc/_api/web/"
    "GetFolderByServerRelativeUrl('/tacrc/resoluciones/año {anio}')/Files"
)


def test_el_listado_json_de_la_biblioteca_se_parsea_con_los_mismos_patrones():
    items = parse_index(
        json.dumps({"d": {"results": _ficheros(2023)}}),
        base_url=_URL_ANIO.replace("{anio}", "2023"),
    )

    por_numero = {r.numero_resolucion: r for r in items}
    assert set(por_numero) == {"468/2023", "1411/2023"}
    res = por_numero["1411/2023"]
    assert res.numero_recurso == "1131/2023"
    assert res.fecha == "2023-10-27"
    assert res.url_pdf == (
        "https://www.hacienda.gob.es/tacrc/resoluciones/a%C3%B1o%202023/"
        "recurso%201131-2023%20mu%2083-2023%20(res%201411)%2027-10-2023.pdf"
    )


def test_el_listado_json_en_forma_nometadata():
    carpeta = {"Name": "Forms", "ServerRelativeUrl": "/tacrc/resoluciones/Forms"}

    items = parse_index(
        json.dumps({"value": [*_ficheros(2016), carpeta]}),
        base_url="https://www.hacienda.gob.es/tacrc/_api/x",
    )

    # Tres recursos acumulados en una resolución: el número sale del «(Res N)»
    # con el año de la fecha. Lo que no es un PDF (la carpeta Forms) se ignora.
    assert [(r.numero_resolucion, r.fecha) for r in items] == [("1048/2016", "2016-12-16")]


def test_un_json_que_no_es_un_listado_no_da_resoluciones():
    assert parse_index('{"error": {"code": "-2147024894"}}', base_url=_URL_ANIO) == []


def test_las_paginas_de_un_indice_por_anios_van_del_cursor_a_hoy():
    urls = tacrc.urls_del_indice(_URL_ANIO, desde_anio=2023, hoy=date(2025, 3, 1))

    assert [anio for anio, _ in urls] == [2023, 2024, 2025]
    assert urls[0][1].endswith("año 2023')/Files")


def test_un_indice_sin_marcador_es_una_sola_pagina():
    assert tacrc.urls_del_indice(_URL_PLENO, desde_anio=2010, hoy=date(2026, 1, 1)) == [
        (None, _URL_PLENO)
    ]


def test_el_valor_por_defecto_de_produccion_sigue_siendo_el_pleno():
    """Cambiarlo encendería el índice completo en el plano del worker sin decidirlo.

    En `scrape-daily.yml` la variable de repo vacía apaga TACRC; en el worker,
    sin la variable, manda este valor por defecto.
    """
    assert Settings.model_fields["TACRC_INDEX_URL"].default.endswith("Resoluciones-Pleno.aspx")
    assert Settings.model_fields["TACRC_PRIMER_ANIO"].default == 2010
    assert tacrc.MARCADOR_ANIO in tacrc.URL_BIBLIOTECA_RESOLUCIONES


def _servir_biblioteca(
    monkeypatch: pytest.MonkeyPatch, roto: dict[int, Exception] | None = None
) -> list[int]:
    """Una página por año; devuelve los años pedidos."""
    pedidos: list[int] = []

    def fetch(url: str | None = None, session: object = None) -> str:
        anio = int(str(url).split("año ")[1][:4])
        pedidos.append(anio)
        if roto and anio in roto:
            raise roto[anio]
        return json.dumps({"d": {"results": _ficheros(anio)}})

    monkeypatch.setattr(tacrc, "fetch_index", fetch)
    return pedidos


def test_run_con_indice_por_anios_desde_el_primer_anio_configurado(db, monkeypatch):
    monkeypatch.setattr(settings, "TACRC_PRIMER_ANIO", 2022)
    respuesta = requests.Response()
    respuesta.status_code = 404
    no_esta = requests.HTTPError("404 Client Error", response=respuesta)
    pedidos = _servir_biblioteca(monkeypatch, roto={2024: no_esta})

    stats = run(_URL_ANIO, hoy=date(2025, 6, 1))

    # 2024 no tiene carpeta (404): un año sin índice no es un error.
    assert pedidos == [2022, 2023, 2024, 2025]
    assert (stats["errores"], stats["nuevas"]) == (0, 3)
    assert db.get_cursor("tacrc")["last_seen_updated"] == "2025-12-04"


def test_run_con_indice_por_anios_retoma_desde_el_anio_del_cursor(db, monkeypatch):
    db.set_cursor("tacrc", last_seen_updated="2023-06-01")
    pedidos = _servir_biblioteca(monkeypatch)

    stats = run(_URL_ANIO, hoy=date(2025, 6, 1))

    assert pedidos == [2023, 2024, 2025]
    # Del 2023 solo entra lo posterior al cursor (la 1411, de octubre).
    assert stats["nuevas"] == 2


def test_un_anio_roto_conserva_lo_anterior_y_no_salta_al_siguiente(db, monkeypatch):
    """Saltar el año roto movería el cursor por encima de él: no se volvería a pedir."""
    monkeypatch.setattr(settings, "TACRC_PRIMER_ANIO", 2020)
    pedidos = _servir_biblioteca(monkeypatch, roto={2023: RuntimeError("timeout")})

    stats = run(_URL_ANIO, hoy=date(2025, 6, 1))

    assert pedidos == [2020, 2021, 2022, 2023]
    assert (stats["errores"], stats["nuevas"]) == (1, 1)
    assert db.get_cursor("tacrc")["last_seen_updated"] == "2020-04-02"


def test_desde_anio_fuerza_un_backfill_que_ignora_el_cursor(db, monkeypatch):
    db.set_cursor("tacrc", last_seen_updated="2025-01-01")
    pedidos = _servir_biblioteca(monkeypatch)

    stats = run(_URL_ANIO, desde_anio=2016, hoy=date(2016, 12, 31))

    assert (pedidos, stats["nuevas"]) == ([2016], 1)


def test_check_con_indice_por_anios_mira_el_anio_en_curso(monkeypatch):
    registro = MagicMock()
    pedidos = _servir_biblioteca(monkeypatch)
    monkeypatch.setattr(tacrc, "_hoy", lambda: date(2023, 11, 2))
    monkeypatch.setattr(tacrc, "log", registro)

    assert tacrc.main(["--check", "--url", _URL_ANIO]) == 0

    assert pedidos == [2023]
    # El informe del --check va al log estructurado (sin print() en scraper/).
    informe = next(c.kwargs for c in registro.info.call_args_list if c.args == ("tacrc_check",))
    assert informe["resoluciones"] == 2


# La petición


def _sesion(texto: str, url: str | None = None) -> Any:
    """Sesión que contesta *texto* desde *url* (la de tras las redirecciones)."""
    respuesta = requests.Response()
    respuesta.status_code = 200
    respuesta.url = url or "https://tribunal.example/"
    respuesta._content = texto.encode()
    return MagicMock(get=MagicMock(return_value=respuesta))


def test_a_la_api_de_sharepoint_se_le_pide_json():
    def cabeceras(url: str) -> dict[str, str]:
        sesion = _sesion("{}")
        tacrc.fetch_index(url, session=sesion)
        return dict(sesion.get.call_args.kwargs.get("headers") or {})

    assert cabeceras(_URL_ANIO.replace("{anio}", "2025"))["Accept"].startswith("application/json")
    assert "Accept" not in cabeceras("https://tribunal.example/index.html")


def test_la_api_de_sharepoint_que_redirige_a_pagenotfound_es_un_error_no_cero_resoluciones():
    """El sitio no contesta 401/403: redirige a su página de «no encontrado».

    ``requests`` la sigue y devuelve 200 con HTML, y sin esta guarda la pasada
    habría terminado «bien» con 0 resoluciones.
    """
    sesion = _sesion(
        "<html>Pagina de archivo no encontrado</html>",
        "https://www.hacienda.gob.es/es-es/Paginas/pagenotfound.aspx",
    )

    with pytest.raises(RuntimeError, match="pagenotfound"):
        tacrc.fetch_index(
            tacrc.URL_BIBLIOTECA_RESOLUCIONES.replace("{anio}", "2026"), session=sesion
        )


# Recorte real del índice del Pleno (bajado el 2026-10-24)


@pytest.fixture(scope="module")
def pleno() -> list[Resolucion]:
    html = Path(__file__).parent / "fixtures" / "tacrc" / "resoluciones_pleno.html"
    return parse_index(html.read_bytes(), base_url=_URL_PLENO)


def test_el_indice_real_del_pleno_se_parsea_entero(pleno: list[Resolucion]) -> None:
    assert len(pleno) == 19
    assert all(r.url_pdf and r.numero_recurso and r.fecha for r in pleno)
    assert all(r.url_pdf.startswith("https://www.hacienda.gob.es/tacrc/") for r in pleno)
    assert [r.fecha[:4] for r in pleno] == sorted(r.fecha[:4] for r in pleno)
    # Son resoluciones doctrinales: el índice las titula por materia, no por fallo.
    assert {r.sentido for r in pleno} == {None}


@pytest.mark.parametrize(
    ("resolucion", "recurso", "fecha"),
    [
        # «recurso 590-2022 ast 33-2022 (res 696) 16-06-2022.pdf»: el recurso es
        # el primer número, no el que sigue a «ast», y la fecha va al final.
        ("696/2022", "590/2022", "2022-06-16"),
        # Un recurso de 2024 resuelto en 2025: cada número lleva su año.
        ("144/2025", "1312/2024", "2025-01-31"),
        # Día de un dígito («27-9-2022») y sufijo «. corregida» tras la fecha.
        ("1113/2022", "998/2022", "2022-09-27"),
        ("1014/2026", "218/2026", "2026-06-11"),
    ],
)
def test_el_indice_real_del_pleno_saca_numero_recurso_y_fecha_del_nombre_del_pdf(
    pleno: list[Resolucion], resolucion: str, recurso: str, fecha: str
) -> None:
    (r,) = (r for r in pleno if r.numero_resolucion == resolucion)
    assert (r.numero_recurso, r.fecha) == (recurso, fecha)
