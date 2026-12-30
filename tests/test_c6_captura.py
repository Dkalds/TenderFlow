"""Colaboración y captura (C6): las reglas puras y las fronteras escritas en el SQL.

Lo que hacen los servicios y las rutas se prueba ejecutándolos en
`test_unit_pursuit_tasks_service.py`, `test_unit_go_no_go_puntuacion_service.py`,
`test_c6_mi_baja.py`, `test_c6_adjuntos_servicio.py` y
`test_unit_rutas_adjuntos_contrato.py`.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from importlib import import_module
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_attachments import PursuitAttachmentsRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import _PRESUPUESTO_DEL_PURSUIT_SQL, PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from services import pursuit_attachments as adjuntos
from services.pursuit_bajas import agrupar, baja_propia_pct
from services.pursuit_menciones import resolver
from shared.go_no_go_template import PESO_DEFECTO, calcular, discrepa, normalizar_pesos


@pytest.mark.parametrize(
    ("puntuaciones", "pesos", "total", "puntuados", "recomendacion"),
    [
        # Contar los ausentes como cero haría que media ficha dijera «no go».
        pytest.param({"encaje": 5, "capacidad": 5}, None, 5.0, 2, "go", id="solo-lo-puntuado"),
        pytest.param({}, None, 0.0, 0, "sin_datos", id="vacia"),
        pytest.param({"encaje": 5, "rentabilidad": 1}, None, 3.0, 2, "go", id="pesos-neutros"),
        pytest.param(
            {"encaje": 5, "rentabilidad": 1},
            {"encaje": 9, "rentabilidad": 1},
            4.6,
            2,
            "go",
            id="pesos-que-mueven",
        ),
        pytest.param({"encaje": 4}, {"encaje": 0, "riesgo": 0}, 4.0, 1, "go", id="pesos-a-cero"),
        pytest.param({"encaje": 9, "capacidad": 3}, None, 3.0, 1, "go", id="fuera-de-rango"),
        pytest.param({"encaje": 1, "capacidad": 1}, None, 1.0, 2, "no_go", id="floja"),
    ],
)
def test_la_ficha_a_medias(
    puntuaciones: dict[str, int],
    pesos: dict[str, float] | None,
    total: float,
    puntuados: int,
    recomendacion: str,
) -> None:
    resultado = calcular(puntuaciones, pesos)
    assert resultado.total == pytest.approx(total)
    assert resultado.criterios_puntuados == puntuados
    assert resultado.recomendacion == recomendacion
    assert resultado.completa is False


def test_un_criterio_sin_peso_usa_el_default_y_no_cero() -> None:
    """«No configurado» y «no cuenta» son cosas distintas."""
    pesos = normalizar_pesos({"encaje": 4})
    assert pesos["encaje"] == 4
    assert pesos["riesgo"] == PESO_DEFECTO


@pytest.mark.parametrize(
    ("decision", "nota", "esperado"), [("go", 1, True), ("no_go", 1, False), (None, 5, False)]
)
def test_la_discrepancia_se_senala(decision: str | None, nota: int, esperado: bool) -> None:
    assert discrepa(decision, calcular({"encaje": nota})) is esperado


@pytest.mark.parametrize(
    ("texto", "user_ids", "ambiguos", "sin_resolver"),
    [
        pytest.param("aviso a @{Marta Sanz}", [2], [], [], id="simple"),
        # Elegir la primera notificaría a la persona equivocada.
        pytest.param("@Ana ¿lo miras?", [], ["Ana"], [], id="ambiguo"),
        pytest.param("Gracias @marta. Mañana lo vemos", [2], [], [], id="punto-final"),
        pytest.param("@{MARTA SÁNZ}", [2], [], [], id="tildes-y-mayusculas"),
        # «AnaRuiz» no es «Ana Ruiz»: resolverlo sería adivinar.
        pytest.param("@AnaRuiz", [], [], ["AnaRuiz"], id="sin-el-espacio"),
        pytest.param("@{Luis Gomez}", [], [], ["Luis Gomez"], id="de-fuera"),
        pytest.param("@{Ana Ruiz} y otra vez @{Ana Ruiz}", [1], [], [], id="repetida"),
    ],
)
def test_resolver_menciones(
    texto: str, user_ids: list[int], ambiguos: list[str], sin_resolver: list[str]
) -> None:
    miembros: list[dict[str, Any]] = [
        {"id": 1, "display_name": "Ana Ruiz"},
        {"id": 2, "display_name": "Marta Sanz"},
        {"id": 3, "display_name": "Ana Prieto"},
    ]
    resultado = resolver(texto, miembros)
    assert resultado.user_ids == user_ids
    assert resultado.ambiguos == ambiguos
    assert resultado.sin_resolver == sin_resolver


def test_un_fallo_al_guardar_menciones_no_tumba_el_comentario(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import db.repositories.pursuit_comments as mod

    def _caida() -> Any:
        raise RuntimeError("BD caída")

    monkeypatch.setattr(mod, "connect", _caida)
    assert mod.PursuitCommentRepository().guardar_menciones(1, [2]) == 0


def test_una_baja_negativa_no_se_esconde() -> None:
    """Ofertar por encima del presupuesto es raro pero real."""
    assert baja_propia_pct(100_000, 110_000) == -10.0


@pytest.mark.parametrize(
    ("referencias", "mercado", "delta"),
    [
        ({("cpv4", "7222"): {"baja_media_pct": 15.0, "contratos": 40}}, 15.0, 5.0),
        # Restar contra un hueco daría un número que parece comparación.
        ({}, None, None),
    ],
    ids=["con-referencia", "sin-referencia"],
)
def test_el_delta_compara_contra_el_mercado(
    referencias: dict[Any, Any], mercado: float | None, delta: float | None
) -> None:
    oferta: Any = {
        "cpv": "72220000",
        "organo_contratacion": "",
        "presupuesto": 100.0,
        "offer_price_eur": 80.0,
    }
    [segmento] = agrupar([oferta], referencias)
    assert segmento.baja_mercado_pct == mercado
    assert segmento.delta_pct == delta


def test_el_presupuesto_de_la_oportunidad_exige_base_sin_iva() -> None:
    """Mezclar bases devolvería una baja del 21 % que es el IVA (C1.1)."""
    for fragmento in (
        "l.importe_tipo = 'sin_iva' THEN l.importe_base_sin_iva",
        "lo.importe_tipo = 'sin_iva' THEN lo.importe",
    ):
        assert fragmento in _PRESUPUESTO_DEL_PURSUIT_SQL


_SOLO_SI_ES_SUYA = "FROM pursuits p WHERE p.id = %s AND p.organization_id = %s"


@pytest.mark.parametrize(
    ("metodo", "fragmento"),
    [
        (PursuitRepository.ofertas_presentadas, "_PRESUPUESTO_DEL_PURSUIT_SQL"),
        # Un SELECT previo dejaría ventana entre comprobar y escribir.
        (PursuitTasksRepository.create, _SOLO_SI_ES_SUYA),
        (PursuitAttachmentsRepository.create, _SOLO_SI_ES_SUYA),
        (PursuitAttachmentsRepository.get, "organization_id = %s"),
        (PursuitAttachmentsRepository.list_for_pursuit, "organization_id = %s"),
        (PursuitAttachmentsRepository.delete, "organization_id = %s"),
        (PursuitAttachmentsRepository.set_indexable, "organization_id = %s"),
        (PursuitTasksRepository.agenda, "t.vence IS NULL, t.vence"),
        # La tarea es trabajo del equipo: se suelta al responsable, no se borra.
        (PursuitTasksRepository.anonymize_user_references, "responsable_user_id = NULL"),
        # La nota es de la persona aunque el favorito sea de la organización.
        (WatchlistRepository.set_nota, "WHERE {_IDENT} AND id_externo = %s"),
        # Como columnas: una línea antes de las cabeceras rompe a pandas y a Excel.
        (PursuitRepository.export_rows, "%s AS organizacion_id, %s AS exportado_en"),
        (OrganizationRepository.contar_dato_corporativo, "pursuit_attachments"),
    ],
    ids=lambda v: v.__qualname__ if callable(v) else None,
)
def test_la_consulta_lleva_su_frontera(metodo: Callable[..., Any], fragmento: str) -> None:
    assert fragmento in inspect.getsource(metodo)


@pytest.mark.parametrize(
    ("metodo", "prohibido"),
    [
        # Si la tocara, cerrar una tarea daría conflicto de concurrencia.
        (PursuitRepository.set_next_action_derivada, "version"),
        (PursuitRepository.set_next_action_derivada, "pursuit_events"),
        (PursuitRepository.set_next_action_derivada, "updated_by_user_id"),
        (PursuitTasksRepository.anonymize_user_references, "DELETE"),
        (WatchlistRepository.set_nota, "organization_id"),
    ],
    ids=lambda v: v.__name__ if callable(v) else v,
)
def test_la_consulta_no_toca(metodo: Callable[..., Any], prohibido: str) -> None:
    """Se mira el cuerpo: los docstrings nombran justo lo que se evita."""
    assert prohibido not in inspect.getsource(metodo).split('"""')[-1]


def test_el_export_declara_organizacion_y_fecha() -> None:
    from services.exports import PURSUIT_COLUMNS

    assert {"organizacion_id", "exportado_en"} <= set(PURSUIT_COLUMNS)


@pytest.mark.parametrize("peligroso", ["=1+1", "+1+1", "-1+1", "@SUM(A1)", "\t=cmd|' /C calc'!A0"])
def test_una_formula_en_el_motivo_de_la_decision_no_se_ejecuta(peligroso: str) -> None:
    from shared.export_safety import sanitize_spreadsheet_record

    limpio = sanitize_spreadsheet_record({"decision_reason": peligroso})
    assert not str(limpio["decision_reason"]).lstrip().startswith(("=", "+", "-", "@"))


@pytest.fixture(scope="module")
def rutas() -> list[str]:
    from api.app import app
    from api.rutas import rutas_planas

    return [r.plantilla for r in rutas_planas(app.routes)]


@pytest.mark.parametrize(
    "estatica",
    [
        "mi-baja",
        "tasks/agenda",
        "adjuntos/{attachment_id}",
        "adjuntos/{attachment_id}/enlace",
        "adjuntos/{attachment_id}/descargar",
        "adjuntos/{attachment_id}/indexable",
    ],
)
def test_la_estatica_va_antes_que_la_parametrica(rutas: list[str], estatica: str) -> None:
    """Declarada después, `/pursuits/mi-baja` entraría por el detalle con
    `pursuit_id="mi-baja"` y devolvería un 422 que no dice nada."""
    ruta = f"/api/v1/pursuits/{estatica}"
    assert ruta in rutas
    assert rutas.index(ruta) < rutas.index("/api/v1/pursuits/{pursuit_id}")


def test_la_nota_admite_identificadores_con_barras(rutas: list[str]) -> None:
    assert "/api/v1/watchlist/items/{id_externo:path}/nota" in rutas


class TestAdjuntosPropios:
    @pytest.mark.parametrize(
        ("filename", "content_type"),
        [
            ("a.exe", "application/x-msdownload"),
            ("a.svg", "image/svg+xml"),  # SVG es XML con scripts.
            ("a.html", "text/html"),
            # Confiar solo en el `Content-Type` es confiar en quien sube el fichero.
            ("propuesta.exe", "application/pdf"),
        ],
    )
    def test_rechaza_lo_que_no_esta_en_la_lista_blanca(
        self, filename: str, content_type: str
    ) -> None:
        with pytest.raises(adjuntos.AttachmentTypeRejected):
            adjuntos.validar(filename=filename, content_type=content_type, size_bytes=10)

    @pytest.mark.parametrize(
        ("filename", "content_type", "normalizado"),
        [
            ("propuesta.pdf", "application/pdf", "application/pdf"),
            ("notas.txt", "text/plain; charset=utf-8", "text/plain"),
        ],
    )
    def test_acepta_y_normaliza_el_tipo(
        self, filename: str, content_type: str, normalizado: str
    ) -> None:
        validado = adjuntos.validar(filename=filename, content_type=content_type, size_bytes=10)
        assert validado == (filename, normalizado)

    @pytest.mark.parametrize(
        ("size_bytes", "error"),
        [(adjuntos.MAX_BYTES + 1, adjuntos.AttachmentTooLarge), (0, adjuntos.AttachmentError)],
        ids=["pasa-del-tope", "vacio"],
    )
    def test_el_tamano_tiene_limites(self, size_bytes: int, error: type[Exception]) -> None:
        with pytest.raises(error):
            adjuntos.validar(
                filename="a.pdf", content_type="application/pdf", size_bytes=size_bytes
            )

    def test_el_tope_tambien_vive_en_la_base(self) -> None:
        """Una ruta nueva que olvide validar choca contra el CHECK de v127."""
        from db.alembic.versions import v127_pursuit_attachments as mig

        fuente = inspect.getsource(mig.upgrade)
        assert "ck_pursuit_attachments_size" in fuente
        assert "26214400" in fuente, "25 MiB, el mismo MAX_BYTES del servicio"

    @pytest.mark.parametrize(
        ("entrada", "esperado"),
        [
            ("../../etc/passwd", "passwd"),
            ("C:\\Users\\yo\\propuesta.pdf", "propuesta.pdf"),
            ("informe final.pdf", "informe final.pdf"),
            ("licitación (2).pdf", "licitación (2).pdf"),
            ('mal"nombre.pdf', "mal_nombre.pdf"),
            ("", "adjunto"),
        ],
    )
    def test_el_nombre_se_sanea(self, entrada: str, esperado: str) -> None:
        """Viaja en `Content-Disposition`: no puede llevar rutas ni comillas."""
        assert adjuntos.sanear_nombre(entrada) == esperado

    def test_la_clave_lleva_la_organizacion_y_la_huella(self) -> None:
        """El prefijo por organización es lo que permite una supresión sin BD."""
        clave = adjuntos.blob_key(organization_id=7, pursuit_id=42, sha256="a" * 64)
        assert clave.endswith("/7/42/" + "a" * 64)

    def test_los_adjuntos_no_comparten_prefijo_con_los_pliegos(self) -> None:
        """Un pliego lo purga la retención a los 24 meses; una propuesta no."""
        from shared.object_store import blob_prefix

        assert adjuntos.attachments_prefix() != blob_prefix()

    @pytest.mark.parametrize(
        ("adjunto", "ttl", "estirar", "valido"),
        [
            pytest.param(99, 600, 0, True, id="vigente"),
            pytest.param(99, -1, 0, False, id="caducado"),
            # La caducidad va dentro de lo firmado; suelta, se editaría en la URL.
            pytest.param(99, 600, 86400, False, id="caducidad-estirada"),
            pytest.param(100, 600, 0, False, id="de-otro-adjunto"),
        ],
    )
    def test_la_firma_del_enlace(self, adjunto: int, ttl: int, estirar: int, valido: bool) -> None:
        query = parse_qs(urlsplit(adjuntos.firmar_descarga(99, ttl=ttl).path).query)
        exp = int(query["exp"][0]) + estirar
        assert adjuntos.verificar_descarga(adjunto, exp=exp, token=query["t"][0]) is valido

    def test_la_descarga_sigue_exigiendo_sesion(self) -> None:
        """La firma acota qué y hasta cuándo; un enlace reenviado no abre nada solo."""
        from fastapi.testclient import TestClient

        from api.app import app

        assert TestClient(app).get(adjuntos.firmar_descarga(99).path).status_code == 401

    @pytest.mark.parametrize(
        "modulo", ["scheduler.jobs.documentos_embeddings", "services.embeddings"]
    )
    def test_el_corpus_publico_no_mira_la_tabla(self, modulo: str) -> None:
        """Un adjunto se indexa con permiso por fichero y en su almacén (ADR-040)."""
        assert "pursuit_attachments" not in inspect.getsource(import_module(modulo))
