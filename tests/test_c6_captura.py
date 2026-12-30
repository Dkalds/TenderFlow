"""Colaboración y captura: la oportunidad como espacio de trabajo (C6).

El stream cubre lo que el plan pedía y que el producto no tenía:

- una oportunidad con **una** `next_action` y **una** fecha, cuando preparar una
  oferta son cinco o diez acciones con responsables distintos (C6.1);
- `decision` sin el porqué, así que dos meses después nadie puede responder «¿en
  qué nos equivocamos al decidir?» (C6.4);
- `bajas/referencia` respondiendo por el mercado y nadie por la baja propia
  (C6.5);
- favoritos sin motivo y comentarios sin destinatario (C6.6, C6.2);
- un tablero que no se podía sacar del producto (C6.7).
"""

from __future__ import annotations

import inspect
from typing import Any, ClassVar

import pytest


def _persona(nombre: str) -> tuple[int, int]:
    """Una cuenta real y su organización personal: ``(user_id, organization_id)``."""
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    user_id = create_user(
        email=f"{nombre}@example.test",
        password_hash="x",  # pragma: allowlist secret -- literal de test
        display_name=nombre,
    )
    return user_id, int(OrganizationRepository().ensure_personal_organization(user_id)["id"])


def _oportunidad(user_id: int, organization_id: int, licitacion_id: str, **campos: Any) -> int:
    """Siembra el expediente y abre su oportunidad. ``campos`` son del expediente."""
    from db.repositories.pursuits import PursuitRepository
    from tests.escenarios import sembrar_licitacion

    sembrar_licitacion(licitacion_id, **{"titulo": f"Servicio {licitacion_id}", **campos})
    fila, _creada = PursuitRepository().create(
        organization_id=organization_id,
        licitacion_id=licitacion_id,
        responsible_user_id=user_id,
        actor_user_id=user_id,
    )
    return int(fila["id"])


def _adjunto(pursuit_id: int, organization_id: int, user_id: int, **campos: Any) -> Any:
    from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

    datos: dict[str, Any] = {
        "blob_key": f"org/{organization_id}/{pursuit_id}/a",
        "filename": "propuesta.pdf",
        "content_type": "application/pdf",
        "size_bytes": 1024,
        "sha256": "a" * 64,
        "uploaded_by_user_id": user_id,
        **campos,
    }
    return PursuitAttachmentsRepository().create(
        pursuit_id=pursuit_id, organization_id=organization_id, **datos
    )


class TestPlantillaGoNoGo:
    """C6.4 / D30 — cinco criterios fijos, pesos por organización."""

    def test_los_cinco_criterios_de_la_decision(self) -> None:
        from shared.go_no_go_template import CRITERIOS

        assert CRITERIOS == ("encaje", "capacidad", "competencia", "rentabilidad", "riesgo")

    def test_el_riesgo_puntua_invertido(self) -> None:
        """5 = poco riesgo, para que la suma tenga una sola dirección."""
        from shared.go_no_go_template import CRITERIO_INVERTIDO, ETIQUETAS

        assert CRITERIO_INVERTIDO == "riesgo"
        assert "riesgo bajo" in ETIQUETAS["riesgo"]

    def test_solo_se_promedian_los_criterios_puntuados(self) -> None:
        """Contar los ausentes como cero haría que media ficha dijera «no go»."""
        from shared.go_no_go_template import calcular

        resultado = calcular({"encaje": 5, "capacidad": 5})
        assert resultado.total == 5.0
        assert resultado.criterios_puntuados == 2
        assert resultado.completa is False
        assert resultado.recomendacion == "go"

    def test_una_ficha_vacia_no_recomienda_nada(self) -> None:
        from shared.go_no_go_template import calcular

        resultado = calcular({})
        assert resultado.recomendacion == "sin_datos"
        assert resultado.completa is False

    def test_los_pesos_mueven_el_resultado(self) -> None:
        from shared.go_no_go_template import calcular

        puntuaciones = {"encaje": 5, "rentabilidad": 1}
        neutral = calcular(puntuaciones)
        sesgado = calcular(puntuaciones, {"encaje": 9, "rentabilidad": 1})
        assert neutral.total == 3.0
        assert sesgado.total > neutral.total

    def test_un_criterio_sin_peso_usa_el_default_y_no_cero(self) -> None:
        """«No configurado» y «no cuenta» son cosas distintas."""
        from shared.go_no_go_template import PESO_DEFECTO, normalizar_pesos

        pesos = normalizar_pesos({"encaje": 4})
        assert pesos["encaje"] == 4
        assert pesos["riesgo"] == PESO_DEFECTO

    def test_todos_los_pesos_a_cero_no_deja_el_total_indefinido(self) -> None:
        from shared.go_no_go_template import calcular

        resultado = calcular({"encaje": 4}, dict.fromkeys(["encaje", "riesgo"], 0.0))
        assert resultado.total == 4.0

    def test_la_puntuacion_fuera_de_rango_se_descarta(self) -> None:
        from shared.go_no_go_template import calcular

        assert calcular({"encaje": 9, "capacidad": 3}).criterios_puntuados == 1

    def test_la_discrepancia_se_señala_pero_no_bloquea(self) -> None:
        """Una plantilla que bloquea se rellena para pasarla."""
        from shared.go_no_go_template import calcular, discrepa

        flojo = calcular(dict.fromkeys(("encaje", "capacidad"), 1))
        assert flojo.recomendacion == "no_go"
        assert discrepa("go", flojo) is True
        assert discrepa("no_go", flojo) is False

    def test_sin_decision_no_hay_discrepancia(self) -> None:
        from shared.go_no_go_template import calcular, discrepa

        assert discrepa(None, calcular({"encaje": 5})) is False


class TestMenciones:
    """C6.2 — el comentario guarda ids, no el nombre resuelto."""

    MIEMBROS: ClassVar[list[dict[str, Any]]] = [
        {"id": 1, "display_name": "Ana Ruiz"},
        {"id": 2, "display_name": "Marta Sanz"},
        {"id": 3, "display_name": "Ana Prieto"},
    ]

    def test_una_mencion_simple_resuelve(self) -> None:
        from services.pursuit_menciones import resolver

        assert resolver("aviso a @{Marta Sanz}", self.MIEMBROS).user_ids == [2]

    def test_un_nombre_ambiguo_no_resuelve_a_nadie(self) -> None:
        """Elegir la primera notificaría a la persona equivocada."""
        from services.pursuit_menciones import resolver

        r = resolver("@Ana ¿lo miras?", self.MIEMBROS)
        assert r.user_ids == []
        assert r.ambiguos == ["Ana"]

    def test_el_punto_final_de_la_frase_no_es_parte_del_nombre(self) -> None:
        """«Gracias @marta.» mencionaba a «marta.», que no es nadie."""
        from services.pursuit_menciones import resolver

        assert resolver("Gracias @marta. Mañana lo vemos", self.MIEMBROS).user_ids == [2]

    def test_las_tildes_y_las_mayusculas_no_importan(self) -> None:
        from services.pursuit_menciones import resolver

        assert resolver("@{MARTA SÁNZ}", self.MIEMBROS).user_ids == [2]

    def test_los_espacios_internos_si_importan(self) -> None:
        """«AnaRuiz» no es «Ana Ruiz»: resolverlo sería adivinar."""
        from services.pursuit_menciones import resolver

        r = resolver("@AnaRuiz", self.MIEMBROS)
        assert r.user_ids == []
        assert r.sin_resolver == ["AnaRuiz"]

    def test_alguien_de_fuera_no_se_puede_mencionar(self) -> None:
        """El filtro es la entrada, no una comprobación posterior."""
        from services.pursuit_menciones import resolver

        assert resolver("@{Luis Gomez}", self.MIEMBROS).user_ids == []

    def test_la_misma_persona_no_se_repite(self) -> None:
        from services.pursuit_menciones import resolver

        assert resolver("@{Ana Ruiz} y otra vez @{Ana Ruiz}", self.MIEMBROS).user_ids == [1]

    def test_un_fallo_de_mencion_no_tumba_el_comentario(self, tmp_db) -> None:
        """La cuenta mencionada ya no existe: se pierde el aviso, no el comentario."""
        from db.repositories.pursuit_comments import PursuitCommentRepository

        user_id, org_id = _persona("menciones")
        pursuit_id = _oportunidad(user_id, org_id, "C6-MENCION")
        repo = PursuitCommentRepository()
        comentario, _ = repo.create(
            organization_id=org_id, pursuit_id=pursuit_id, author_user_id=user_id, body="Ojo"
        )

        assert repo.guardar_menciones(int(comentario["id"]), [user_id + 999]) == 0

        filas, _total = repo.list_for_pursuit(org_id, pursuit_id)
        assert [f["body"] for f in filas] == ["Ojo"]


class TestMiBaja:
    """C6.5 — la otra mitad de `bajas/referencia`."""

    def test_se_agrupa_por_cpv4_y_por_organo(self) -> None:
        from services.pursuit_bajas import agrupar

        ofertas = [
            {
                "cpv": "72220000",
                "organo_contratacion": "Ayuntamiento de X",
                "presupuesto": 100.0,
                "offer_price_eur": 80.0,
            }
        ]
        segmentos = {(s.segmento, s.clave) for s in agrupar(ofertas, {})}
        assert ("cpv4", "7222") in segmentos
        assert ("organo", "Ayuntamiento de X") in segmentos

    def test_por_debajo_de_cinco_ofertas_lo_declara(self) -> None:
        """Se devuelve igual, con su `n`: no saberlo es lo que engaña."""
        from services.pursuit_bajas import MIN_OFERTAS_POR_SEGMENTO, agrupar

        ofertas = [
            {
                "cpv": "72220000",
                "organo_contratacion": "",
                "presupuesto": 100.0,
                "offer_price_eur": 80.0,
            }
        ] * 2
        segmento = agrupar(ofertas, {})[0]
        assert segmento.n == 2
        assert segmento.suficiente is False
        assert MIN_OFERTAS_POR_SEGMENTO == 5

    def test_sin_referencia_no_hay_delta(self) -> None:
        """Restar contra un hueco daría un número que parece comparación."""
        from services.pursuit_bajas import agrupar

        ofertas = [
            {
                "cpv": "72220000",
                "organo_contratacion": "",
                "presupuesto": 100.0,
                "offer_price_eur": 80.0,
            }
        ]
        assert agrupar(ofertas, {})[0].delta_pct is None

    def test_el_delta_compara_contra_el_mercado(self) -> None:
        from services.pursuit_bajas import agrupar

        ofertas = [
            {
                "cpv": "72220000",
                "organo_contratacion": "",
                "presupuesto": 100.0,
                "offer_price_eur": 80.0,
            }
        ]
        referencias = {("cpv4", "7222"): {"baja_media_pct": 15.0, "contratos": 40}}
        segmento = agrupar(ofertas, referencias)[0]
        assert segmento.baja_mercado_pct == 15.0
        assert segmento.delta_pct == 5.0

    def test_solo_importes_de_base_declarada(self, tmp_db) -> None:
        """Mezclar bases devolvería una baja del 21 % que es el IVA (C1.1).

        La oferta a un lote la fija ``tests/test_baja_por_lote.py``; aquí, la
        que va al expediente entero.
        """
        from db.database import connect
        from db.repositories.pursuits import PursuitRepository

        user_id, org_id = _persona("mi-baja")
        for licitacion_id, tipo in (("C6-SIN-IVA", "sin_iva"), ("C6-CON-IVA", "con_iva")):
            _oportunidad(
                user_id,
                org_id,
                licitacion_id,
                importe=121_000.0,
                importe_base_sin_iva=100_000.0,
                importe_tipo=tipo,
            )
        with connect() as conn:
            conn.execute("UPDATE pursuits SET offer_price_eur = 80000")

        ofertas = PursuitRepository().ofertas_presentadas(org_id)
        assert [(o["licitacion_id"], o["presupuesto"]) for o in ofertas] == [
            ("C6-SIN-IVA", 100_000.0)
        ]


class TestTareas:
    """C6.1 — `next_action` pasa a derivarse, no a desaparecer."""

    def test_la_derivada_no_toca_la_version_ni_el_ledger(self, tmp_db) -> None:
        """Si lo hiciera, cerrar una tarea daría conflicto de concurrencia."""
        from db.database import connect
        from db.repositories.pursuits import PursuitRepository

        user_id, org_id = _persona("derivada")
        pursuit_id = _oportunidad(user_id, org_id, "C6-DERIVADA")

        def leer() -> tuple[Any, ...]:
            with connect() as conn:
                return tuple(
                    conn.execute(
                        "SELECT next_action, next_action_due, version, updated_by_user_id, "
                        "(SELECT COUNT(*) FROM pursuit_events e WHERE e.pursuit_id = p.id) "
                        "FROM pursuits p WHERE id = %s",
                        (pursuit_id,),
                    ).fetchone()
                )

        antes = leer()
        PursuitRepository().set_next_action_derivada(
            org_id, pursuit_id, titulo="Pedir el aval", vence="2027-01-10"
        )

        assert leer() == ("Pedir el aval", "2027-01-10", *antes[2:])

    def test_la_agenda_ordena_los_sin_fecha_al_final(self, tmp_db) -> None:
        from db.repositories.pursuit_tasks import PursuitTasksRepository

        user_id, org_id = _persona("agenda")
        pursuit_id = _oportunidad(user_id, org_id, "C6-AGENDA")
        repo = PursuitTasksRepository()
        for titulo, vence in (("sin", None), ("tarde", "2027-02-01"), ("pronto", "2027-01-01")):
            repo.create(pursuit_id=pursuit_id, organization_id=org_id, titulo=titulo, vence=vence)

        assert [t["titulo"] for t in repo.agenda(org_id)] == ["pronto", "tarde", "sin"]

    def test_no_se_crea_una_tarea_en_la_oportunidad_de_otra_organizacion(self, tmp_db) -> None:
        """La pertenencia va en el INSERT: un SELECT previo dejaría una ventana."""
        from db.repositories.pursuit_tasks import PursuitTasksRepository

        ana, org_a = _persona("tareas-a")
        _bea, org_b = _persona("tareas-b")
        pursuit_a = _oportunidad(ana, org_a, "C6-TAREA-A")
        repo = PursuitTasksRepository()

        assert repo.create(pursuit_id=pursuit_a, organization_id=org_b, titulo="Intrusa") is None
        assert repo.list_by_pursuit(org_a, pursuit_a) == []
        assert repo.list_by_pursuit(org_b, pursuit_a) == []

    def test_borrar_una_cuenta_no_borra_su_tarea(self, tmp_db) -> None:
        """Se suelta el nombre; el trabajo del equipo y el de los demás, no."""
        from db.repositories.pursuit_tasks import PursuitTasksRepository

        ana, org_id = _persona("tarea-ana")
        bea, _ = _persona("tarea-bea")
        pursuit_id = _oportunidad(ana, org_id, "C6-BAJA")
        repo = PursuitTasksRepository()
        for titulo, responsable in (("de Ana", ana), ("de Bea", bea)):
            repo.create(
                pursuit_id=pursuit_id,
                organization_id=org_id,
                titulo=titulo,
                responsable_user_id=responsable,
            )

        repo.anonymize_user_references(ana)

        tareas = repo.list_by_pursuit(org_id, pursuit_id)
        assert {t["titulo"]: t["responsable_user_id"] for t in tareas} == {
            "de Ana": None,
            "de Bea": bea,
        }


class TestNotaDelFavorito:
    """C6.6 — la nota es personal aunque el favorito sea de la organización."""

    def test_cada_persona_escribe_solo_su_nota(self, tmp_db) -> None:
        """Dos personas del equipo siguen el mismo expediente, una compartiéndolo."""
        from db.database import connect
        from db.repositories.watchlist import WatchlistRepository
        from tests.escenarios import sembrar_licitacion

        ana, org_id = _persona("nota-ana")
        bea, _ = _persona("nota-bea")
        sin_favorito, _ = _persona("nota-sin")
        sembrar_licitacion("C6-NOTA", "Servicio")
        repo = WatchlistRepository()
        repo.add_item(ana, "C6-NOTA", org_id, "organization")
        repo.add_item(bea, "C6-NOTA", org_id)

        assert repo.set_nota(ana, "C6-NOTA", "de Ana") is True
        assert repo.set_nota(bea, "C6-NOTA", "de Bea") is True
        assert repo.set_nota(sin_favorito, "C6-NOTA", "intrusa") is False

        with connect() as conn:
            filas = conn.execute("SELECT user_id, nota FROM watchlist_items").fetchall()
        assert {int(f[0]): f[1] for f in filas} == {ana: "de Ana", bea: "de Bea"}

    def test_la_nota_viaja_en_el_listado(self) -> None:
        from shared.dto import WatchlistFavoriteItem

        assert "nota" in WatchlistFavoriteItem.model_fields

    def test_la_ruta_existe(self) -> None:
        from api.app import app
        from api.rutas import rutas_planas

        # OpenAPI borra el conversor: hay que mirar la plantilla registrada.
        rutas = {r.plantilla for r in rutas_planas(app.routes)}
        # `:path` en el patrón: los identificadores de PLACSP llevan barras.
        assert "/api/v1/watchlist/items/{id_externo:path}/nota" in rutas


class TestExportDelPipeline:
    """C6.7 — el tablero se puede sacar del producto."""

    def test_el_csv_declara_organizacion_y_fecha_y_no_ejecuta_formulas(self, tmp_db) -> None:
        """El origen va en columnas: una línea antes de las cabeceras rompe a pandas y a Excel."""
        import csv
        import io
        from datetime import UTC, datetime

        from services.exports import render_pursuits_export

        user_id, org_id = _persona("export")
        _oportunidad(user_id, org_id, "C6-EXPORT", titulo="=1+1")

        contenido, _tipo, total = render_pursuits_export(user_id, formato="csv")

        [fila] = csv.DictReader(io.StringIO(contenido.decode("utf-8-sig")), delimiter=";")
        assert total == 1
        assert fila["licitacion_id"] == "C6-EXPORT"
        assert fila["tender_title"] == "'=1+1"
        assert fila["organizacion_id"] == str(org_id)
        exportado = datetime.fromisoformat(fila["exportado_en"])
        assert abs((datetime.now(UTC) - exportado).total_seconds()) < 600

    @pytest.mark.parametrize(
        "peligroso", ["=1+1", "+1+1", "-1+1", "@SUM(A1)", "\t=cmd|' /C calc'!A0"]
    )
    def test_una_formula_en_el_motivo_de_la_decision_no_se_ejecuta(self, peligroso: str) -> None:
        from shared.export_safety import sanitize_spreadsheet_record

        limpio = sanitize_spreadsheet_record({"decision_reason": peligroso})
        assert not str(limpio["decision_reason"]).lstrip().startswith(("=", "+", "-", "@"))


class TestOrdenDeRutas:
    """Las rutas estáticas bajo `/pursuits` no pueden quedar ensombrecidas.

    FastAPI resuelve por orden de declaración: `/pursuits/mi-baja` declarada
    después de `/pursuits/{pursuit_id}` entra por el detalle con
    `pursuit_id="mi-baja"` y devuelve un 422 que no dice nada. Pasó al escribir
    C6 y este test es lo que impide que vuelva a pasar.
    """

    @pytest.mark.parametrize(
        "estatica",
        [
            "/api/v1/pursuits/mi-baja",
            "/api/v1/pursuits/tasks/agenda",
            "/api/v1/pursuits/adjuntos/{attachment_id}",
            "/api/v1/pursuits/adjuntos/{attachment_id}/enlace",
            "/api/v1/pursuits/adjuntos/{attachment_id}/descargar",
            "/api/v1/pursuits/adjuntos/{attachment_id}/indexable",
        ],
    )
    def test_la_estatica_va_antes_que_la_parametrica(self, estatica: str) -> None:
        from api.app import app
        from api.rutas import rutas_planas

        rutas = [r.plantilla for r in rutas_planas(app.routes)]
        assert estatica in rutas, f"{estatica} no está registrada"
        assert rutas.index(estatica) < rutas.index("/api/v1/pursuits/{pursuit_id}")

    def test_las_rutas_de_tareas_y_go_no_go_existen(self) -> None:
        from api.app import app

        rutas = set(app.openapi()["paths"])
        for ruta in (
            "/api/v1/pursuits/{pursuit_id}/tasks",
            "/api/v1/pursuits/{pursuit_id}/tasks/{task_id}",
            "/api/v1/pursuits/{pursuit_id}/go-no-go",
            "/api/v1/organizations/go-no-go/weights",
        ):
            assert ruta in rutas, f"falta {ruta}"


class TestAdjuntosPropios:
    """C6.3 — la propuesta del equipo vive en el producto, no en el disco de alguien.

    El ítem estuvo bloqueado hasta que `master` trajo el almacén de objetos de
    v2 S8.1. Lo que se prueba aquí es lo que el plan pide como criterio: límite
    de tamaño y de tipos, un enlace caducado que devuelve 403, y que el RAG no
    indexe adjuntos propios salvo opt-in por adjunto.
    """

    # ── Límite de tipos ──────────────────────────────────────────────────

    def test_el_tipo_va_por_lista_blanca(self) -> None:
        """Una lista negra es una carrera que se pierde: basta un formato nuevo."""
        from services.pursuit_attachments import TIPOS_PERMITIDOS, AttachmentTypeRejected, validar

        assert "application/x-msdownload" not in TIPOS_PERMITIDOS
        assert "image/svg+xml" not in TIPOS_PERMITIDOS, "SVG es XML con scripts"
        assert "text/html" not in TIPOS_PERMITIDOS
        with pytest.raises(AttachmentTypeRejected):
            validar(filename="a.exe", content_type="application/x-msdownload", size_bytes=10)

    def test_el_tipo_y_la_extension_tienen_que_concordar(self) -> None:
        """Confiar solo en el `Content-Type` es confiar en quien sube el fichero."""
        from services.pursuit_attachments import AttachmentTypeRejected, validar

        with pytest.raises(AttachmentTypeRejected):
            validar(filename="propuesta.exe", content_type="application/pdf", size_bytes=10)
        nombre, tipo = validar(
            filename="propuesta.pdf", content_type="application/pdf", size_bytes=10
        )
        assert (nombre, tipo) == ("propuesta.pdf", "application/pdf")

    def test_el_content_type_con_parametros_se_normaliza(self) -> None:
        from services.pursuit_attachments import validar

        _, tipo = validar(
            filename="notas.txt", content_type="text/plain; charset=utf-8", size_bytes=5
        )
        assert tipo == "text/plain"

    # ── Límite de tamaño ─────────────────────────────────────────────────

    def test_el_tope_por_fichero_se_aplica(self) -> None:
        from services.pursuit_attachments import MAX_BYTES, AttachmentTooLarge, validar

        with pytest.raises(AttachmentTooLarge):
            validar(filename="grande.pdf", content_type="application/pdf", size_bytes=MAX_BYTES + 1)

    def test_un_fichero_vacio_no_es_un_adjunto(self) -> None:
        from services.pursuit_attachments import AttachmentError, validar

        with pytest.raises(AttachmentError):
            validar(filename="vacio.pdf", content_type="application/pdf", size_bytes=0)

    def test_el_tope_tambien_vive_en_la_base(self, tmp_db) -> None:
        """Una ruta nueva que olvide validar choca contra el CHECK de v127."""
        from psycopg.errors import CheckViolation

        from services.pursuit_attachments import MAX_BYTES

        user_id, org_id = _persona("tope")
        pursuit_id = _oportunidad(user_id, org_id, "C6-TOPE")

        with pytest.raises(CheckViolation):
            _adjunto(pursuit_id, org_id, user_id, size_bytes=MAX_BYTES + 1)
        assert _adjunto(pursuit_id, org_id, user_id, size_bytes=MAX_BYTES) is not None

    # ── Nombre de fichero ────────────────────────────────────────────────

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
        from services.pursuit_attachments import sanear_nombre

        assert sanear_nombre(entrada) == esperado

    # ── Clave del objeto ─────────────────────────────────────────────────

    def test_la_clave_lleva_la_organizacion_y_la_huella(self) -> None:
        """El prefijo por organización es lo que permite una supresión sin BD."""
        from services.pursuit_attachments import blob_key

        clave = blob_key(organization_id=7, pursuit_id=42, sha256="a" * 64)
        assert clave.endswith("/7/42/" + "a" * 64)

    def test_los_adjuntos_no_comparten_prefijo_con_los_pliegos(self) -> None:
        """Un pliego lo purga la retención a los 24 meses; una propuesta no."""
        from services.pursuit_attachments import attachments_prefix
        from shared.object_store import blob_prefix

        assert attachments_prefix() != blob_prefix()

    # ── Enlace firmado y caducidad ───────────────────────────────────────

    def test_un_enlace_vigente_verifica(self) -> None:
        from urllib.parse import parse_qs, urlsplit

        from services.pursuit_attachments import firmar_descarga, verificar_descarga

        enlace = firmar_descarga(99)
        query = parse_qs(urlsplit(enlace.path).query)
        assert verificar_descarga(99, exp=int(query["exp"][0]), token=query["t"][0])

    def test_un_enlace_caducado_no_verifica(self) -> None:
        """El criterio del plan: un enlace caducado devuelve 403."""
        from urllib.parse import parse_qs, urlsplit

        from services.pursuit_attachments import firmar_descarga, verificar_descarga

        enlace = firmar_descarga(99, ttl=-1)
        query = parse_qs(urlsplit(enlace.path).query)
        assert not verificar_descarga(99, exp=int(query["exp"][0]), token=query["t"][0])

    def test_estirar_la_caducidad_invalida_la_firma(self) -> None:
        """La caducidad va DENTRO de lo firmado; suelta, se editaría en la URL."""
        from urllib.parse import parse_qs, urlsplit

        from services.pursuit_attachments import firmar_descarga, verificar_descarga

        enlace = firmar_descarga(99)
        query = parse_qs(urlsplit(enlace.path).query)
        estirado = int(query["exp"][0]) + 86400
        assert not verificar_descarga(99, exp=estirado, token=query["t"][0])

    def test_la_firma_de_un_adjunto_no_vale_para_otro(self) -> None:
        from urllib.parse import parse_qs, urlsplit

        from services.pursuit_attachments import firmar_descarga, verificar_descarga

        enlace = firmar_descarga(99)
        query = parse_qs(urlsplit(enlace.path).query)
        assert not verificar_descarga(100, exp=int(query["exp"][0]), token=query["t"][0])

    def test_la_descarga_sigue_exigiendo_sesion(self, client) -> None:
        """Un enlace vigente reenviado no abre nada sin autenticarse."""
        from services.pursuit_attachments import firmar_descarga

        assert client.get(firmar_descarga(99).path).status_code == 401

    # ── El RAG no los indexa ─────────────────────────────────────────────

    def test_ningun_camino_de_indexacion_mira_la_tabla(self) -> None:
        """El RAG de pliegos lee `documentos`, no adjuntos propios.

        Desde v179 un adjunto se indexa con permiso por fichero, pero en su
        almacén (`services/memoria_organizacion.py`, ADR-040): el job del
        corpus público y el motor de embeddings siguen sin nombrar la tabla.
        """
        import inspect as _inspect

        import scheduler.jobs.documentos_embeddings as job
        import services.embeddings as emb

        for modulo in (job, emb):
            assert "pursuit_attachments" not in _inspect.getsource(modulo), (
                f"{modulo.__name__} no puede alcanzar los adjuntos propios sin opt-in"
            )

    # ── Frontera de organización ─────────────────────────────────────────

    def test_no_se_adjunta_a_la_oportunidad_de_otra_organizacion(self, tmp_db) -> None:
        from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

        ana, org_a = _persona("adjuntar-a")
        bea, org_b = _persona("adjuntar-b")
        pursuit_a = _oportunidad(ana, org_a, "C6-ADJ-CREAR")

        assert _adjunto(pursuit_a, org_b, bea) is None
        repo = PursuitAttachmentsRepository()
        assert repo.list_for_pursuit(pursuit_a, organization_id=org_a) == []
        assert repo.list_for_pursuit(pursuit_a, organization_id=org_b) == []

    def test_otra_organizacion_no_lee_ni_cambia_un_adjunto(self, tmp_db) -> None:
        from db.repositories.pursuit_attachments import PursuitAttachmentsRepository

        ana, org_a = _persona("adjuntos-a")
        bea, org_b = _persona("adjuntos-b")
        pursuit_a = _oportunidad(ana, org_a, "C6-ADJ-LEER")
        adjunto = _adjunto(pursuit_a, org_a, ana)
        repo = PursuitAttachmentsRepository()

        assert repo.get(adjunto["id"], organization_id=org_b) is None
        assert repo.list_for_pursuit(pursuit_a, organization_id=org_b) == []
        assert repo.set_indexable(adjunto["id"], organization_id=org_b, indexable=True) is None
        assert repo.delete(adjunto["id"], organization_id=org_b, actor_user_id=bea) is None

        assert repo.get(adjunto["id"], organization_id=org_a) == adjunto

    # ── GDPR: dato corporativo ───────────────────────────────────────────

    def test_la_advertencia_de_borrado_cuenta_lo_que_se_lleva(self, tmp_db) -> None:
        """Un recuento que falla sale como ``-1`` sin lanzar: aquí se vería."""
        from db.repositories.organizations import OrganizationRepository
        from db.repositories.pursuit_comments import PursuitCommentRepository

        user_id, org_id = _persona("advertencia")
        pursuit_id = _oportunidad(user_id, org_id, "C6-ADVERTENCIA")
        PursuitCommentRepository().create(
            organization_id=org_id, pursuit_id=pursuit_id, author_user_id=user_id, body="Ojo"
        )
        _adjunto(pursuit_id, org_id, user_id)

        assert OrganizationRepository().contar_dato_corporativo(org_id) == {
            "oportunidades": 1,
            "comentarios": 1,
            "miembros": 1,
            "adjuntos": 1,
            "documentos": 0,
        }

    def test_subir_no_necesita_python_multipart(self) -> None:
        """D31 no pre-autoriza esa dependencia; el cuerpo crudo evita añadirla."""
        import api.routes.pursuits as mod
        from api.routes._ficheros import leer_fichero

        fuente = inspect.getsource(mod.post_pursuit_adjunto)
        assert "UploadFile" not in fuente
        assert "await leer_fichero(request)" in fuente
        assert "await request.body()" in inspect.getsource(leer_fichero)
