"""``GET /admin/pliegos``: hasta dónde llega el pliego de lo que admite ofertas hoy."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from api.routes.admin_pliegos import componer_resumen
from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from shared.cache import reset_cache
from shared.dates import hoy_peninsular
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.dedupe_comun import marcar
from tests.escenarios import sembrar_licitacion

RUTA = "/api/v1/admin/pliegos"
_VACIA = "El proveedor devolvió una respuesta vacía tras 3 intentos."
_SIN_PLIEGO = "La licitación no referencia ningún pliego descargable; la ficha necesita uno."


@pytest.fixture()
def admin(api_db) -> dict[str, str]:
    reset_cache("admin")
    admin_id = dueno_de_prueba("admin", admin=True)
    return {"X-API-Key": clave_de_prueba("admin-ops", scopes="*", user_id=admin_id)}


def _documento(licitacion_id: str, *, leido: bool, tipo: str = "legal") -> int:
    repo = DocumentosRepository()
    uri = f"https://example.test/{licitacion_id}-{tipo}.pdf"
    repo.upsert_meta(licitacion_id, [DocumentoReferencia(tipo=tipo, uri=uri)])
    with connect() as c:
        fila = c.execute("SELECT id FROM documentos WHERE uri = %s", (uri,)).fetchone()
    if leido:
        repo.mark_extracted(int(fila[0]), texto="Pliego", sha256=uri, pages=["Pliego"])
    return int(fila[0])


def _ficha(
    licitacion_id: str, status: str, *, error: str | None = None, modelo: str = "modelo-a"
) -> None:
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status=status,
        extraction_version="v1",
        model=modelo,
        facts=None if status == "failed" else {"lots": []},
        field_count=0,
        evidence_count=0,
        error_detail=error,
    )


def _sembrar() -> None:
    """Uno en cada peldaño y, fuera del recuento, lo que no está en juego."""
    for i, (nombre, leido, ficha) in enumerate(
        [
            ("SIN-DOCS", None, None),
            ("SIN-LEER", False, None),
            ("SIN-FICHA", True, None),
            ("ENTERA", True, "extracted"),
            ("A-REVISAR", True, "needs_review"),
            ("EN-BLANCO", True, "failed"),
        ]
    ):
        sembrar_licitacion(nombre, f"Contrato {nombre}", fecha_limite=f"2099-01-{20 - i}")
        if leido is not None:
            _documento(nombre, leido=leido)
        if ficha:
            _ficha(nombre, ficha, error=_VACIA if ficha == "failed" else None)

    sembrar_licitacion("VENCIDA", "Contrato vencido", fecha_limite="2020-01-15")
    sembrar_licitacion("ADJUDICADA", "Contrato adjudicado", estado="ADJ")
    sembrar_licitacion("COPIA", "Contrato repetido", fuente="pscp")
    marcar("COPIA", "ENTERA")
    for fuera in ("VENCIDA", "ADJUDICADA", "COPIA"):
        _documento(fuera, leido=True)
        _ficha(fuera, "failed", error=_VACIA)


def test_quien_no_es_administrador_no_entra(client) -> None:
    propia = {"X-API-Key": clave_de_prueba("de-usuario", scopes="*")}
    assert client.get(RUTA, headers=propia).status_code == 403


def test_el_embudo_cuenta_solo_lo_que_admite_ofertas_y_una_vez(client, admin) -> None:
    _sembrar()

    r = client.get(RUTA, headers=admin)

    assert r.status_code == 200, r.text
    datos = r.json()
    assert datos["embudo"] == {
        "en_plazo": 6,
        "con_documentos": 5,
        "con_texto": 4,
        # La que tiene algo por confirmar también se enseña.
        "con_ficha": 2,
        "ficha_fallida": 1,
    }
    assert datos["motivos"] == [
        {"origen": "proveedor", "motivo": "El proveedor de IA contestó en blanco", "n": 1}
    ]


def test_los_que_tienen_documentos_y_no_ficha_salen_por_fecha_de_cierre(client, admin) -> None:
    _sembrar()

    datos = client.get(RUTA, headers=admin).json()

    assert datos["sin_ficha_total"] == 3
    assert [(e["id_externo"], e["motivo"], e["intentos"]) for e in datos["sin_ficha"]] == [
        ("EN-BLANCO", "El proveedor de IA contestó en blanco", 1),
        ("SIN-FICHA", None, 0),
        ("SIN-LEER", "Quedan documentos por descargar", 0),
    ]
    assert all(e["se_puede_pedir"] for e in datos["sin_ficha"])


@pytest.mark.parametrize(
    ("estados", "motivo", "se_puede_pedir"),
    [
        (["pending", "error"], "Quedan documentos por descargar", True),
        (["error", "sin_texto"], "No se pudieron descargar o leer los documentos", True),
        (["downloaded"], "Los documentos están descargados, pero sin leer", False),
        (["unsupported"], "El pliego está en un formato que no sabemos leer", False),
        (["sin_texto"], "El pliego está escaneado y no se le pudo sacar el texto", False),
    ],
)
def test_sin_texto_el_motivo_es_el_estado_de_sus_documentos(
    client, admin, estados: list[str], motivo: str, se_puede_pedir: bool
) -> None:
    sembrar_licitacion("SIN-TEXTO", "Contrato sin texto")
    for tipo, estado in zip(("legal", "technical"), estados, strict=False):
        documento = _documento("SIN-TEXTO", leido=False, tipo=tipo)
        with connect() as c:
            c.execute("UPDATE documentos SET status = %s WHERE id = %s", (estado, documento))
    # Un intento anterior no manda: dice lo que pasaba entonces con los documentos.
    _ficha("SIN-TEXTO", "failed", error=_SIN_PLIEGO)

    (fila,) = client.get(RUTA, headers=admin).json()["sin_ficha"]

    assert (fila["motivo"], fila["se_puede_pedir"]) == (motivo, se_puede_pedir)
    assert fila["intentos"] == 1


@pytest.mark.parametrize("estado", ["pending", "error"])
def test_lo_que_placsp_aun_no_ha_publicado_no_se_puede_pedir(client, admin, estado: str) -> None:
    sembrar_licitacion("ANUNCIADO", "Contrato anunciado", tipos_anuncio="DOC_CN")
    uri = "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet?x=1"
    DocumentosRepository().upsert_meta("ANUNCIADO", [DocumentoReferencia(tipo="legal", uri=uri)])
    with connect() as c:
        c.execute("UPDATE documentos SET status = %s", (estado,))

    (fila,) = client.get(RUTA, headers=admin).json()["sin_ficha"]

    assert fila["motivo"] == "PLACSP anuncia el pliego, pero aún no lo ha publicado"
    assert fila["se_puede_pedir"] is False


def test_un_acta_o_un_documento_retirado_no_son_pliego(tmp_db) -> None:
    sembrar_licitacion("CON-ACTA", "Contrato con acta")
    _documento("CON-ACTA", leido=True, tipo="acta")
    sembrar_licitacion("RETIRADO", "Contrato con el pliego retirado")
    retirado = _documento("RETIRADO", leido=True)
    with connect() as c:
        c.execute("UPDATE documentos SET retirado_at = now() WHERE id = %s", (retirado,))

    filas = TenderFactSheetsRepository().pliegos_en_plazo()

    assert {(f["con_documentos"], f["con_texto"]) for f in filas} == {(False, False)}
    assert len(filas) == 2


def test_cada_dia_dice_que_modelo_hizo_las_fichas_y_ninguno_se_salta(client, admin) -> None:
    _sembrar()
    ayer = datetime.now(UTC) - timedelta(days=1)
    with connect() as c:
        c.execute(
            "UPDATE tender_fact_sheets SET updated_at = %s, model = 'modelo-b' "
            "WHERE licitacion_id = 'VENCIDA'",
            (ayer.isoformat(),),
        )
        c.execute(
            "UPDATE tender_fact_sheets SET updated_at = %s WHERE licitacion_id = 'COPIA'",
            ((ayer - timedelta(days=30)).isoformat(),),
        )

    dias = client.get(RUTA, headers=admin).json()["dias"]

    hoy = hoy_peninsular()
    assert [d["dia"] for d in dias] == [(hoy - timedelta(days=n)).isoformat() for n in range(14)]
    assert dias[0] == {"dia": hoy.isoformat(), "modelo": "modelo-a", "hechas": 2, "fallidas": 2}
    assert (dias[1]["modelo"], dias[1]["hechas"], dias[1]["fallidas"]) == ("modelo-b", 0, 1)
    assert dias[2] == {
        "dia": (hoy - timedelta(days=2)).isoformat(),
        "modelo": None,
        "hechas": 0,
        "fallidas": 0,
    }


def test_un_dia_con_dos_modelos_son_dos_filas_y_los_motivos_van_de_mas_a_menos() -> None:
    ahora = datetime(2026, 12, 31, 12, tzinfo=UTC)

    def _fallido(n: int, error: str) -> dict[str, object]:
        return {
            "id_externo": f"E{n}",
            "titulo": None,
            "fecha_limite": None,
            "con_documentos": True,
            "con_texto": True,
            "ficha_visible": False,
            "ficha_fallida": True,
            "error_detail": error,
            "intentos": 1,
        }

    res = componer_resumen(
        [_fallido(n, _SIN_PLIEGO if n == 0 else f"{_VACIA} Caso {n}") for n in range(25)],
        [
            {"dia": "2026-12-31", "modelo": "a", "hechas": 0, "fallidas": 3},
            {"dia": "2026-12-31", "modelo": "b", "hechas": 5, "fallidas": 0},
        ],
        ahora=ahora,
    )

    assert [(d.modelo, d.hechas) for d in res.dias[:2]] == [("a", 0), ("b", 5)]
    assert len(res.dias) == 15
    assert [(m.origen, m.n) for m in res.motivos] == [("proveedor", 24), ("documento", 1)]
    # La lista se recorta y el total lo dice.
    assert (len(res.sin_ficha), res.sin_ficha_total) == (20, 25)
