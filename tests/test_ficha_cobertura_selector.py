"""Qué licitaciones entran en el lote nocturno de fichas y en qué orden.

``list_pending_licitaciones`` ordena: oportunidad abierta, favorito, abierta con
plazo que casa con una regla de vigilancia, la que encaja con las tecnologías de
alguna organización, el resto de lo abierto con plazo y, al final, lo cerrado.
Una ficha ``failed`` solo vuelve si su licitación sigue abierta (o tiene
favorito u oportunidad) y el fallo puede no repetirse.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from scheduler.jobs import documentos_embeddings
from services import watchlist_rules
from services.watchlist_rules import (
    WatchlistRule,
    abiertas_por_organizacion,
    create_rule,
    ids_abiertas_que_casan,
    reglas_activas,
)
from tests.usuarios import crear_usuario_con_organizacion

_HOY = datetime.now(UTC).date()
_EN_UN_MES = (_HOY + timedelta(days=30)).isoformat()
_AYER = (_HOY - timedelta(days=1)).isoformat()
_VIGENTE = "tender-facts-test-v2"
_ANTERIOR = "tender-facts-test-v1"
_ERROR_PROVEEDOR = "El proveedor rechazó la API key (HTTP 401) para m: revisa la credencial"
_ERROR_SIN_PLIEGO = (
    "La licitación no referencia ningún pliego descargable; "
    "la ficha necesita al menos un documento adjunto en PLACSP."
)


def _sembrar(
    id_externo: str,
    *,
    titulo: str = "Contrato",
    estado: str = "PUB",
    fecha_limite: str = _EN_UN_MES,
    tecnologia: str | None = None,
    ml_tecnologias: str | None = None,
) -> None:
    """Una licitación con una página de pliego extraída (candidata a ficha)."""
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, estado, fecha_limite, "
            "tecnologia, ml_tecnologias, fecha_extraccion) "
            "VALUES (%s, %s, 'placsp', %s, %s, %s, %s, CURRENT_TIMESTAMP)",
            (id_externo, titulo, estado, fecha_limite, tecnologia, ml_tecnologias),
        )
    repo = DocumentosRepository()
    repo.upsert_meta(
        id_externo,
        [DocumentoReferencia(tipo="legal", uri=f"https://example.test/{id_externo}.pdf")],
    )
    doc = repo.list_by_licitacion(id_externo)[0]
    repo.mark_extracted(int(doc["id"]), texto="pliego", sha256=id_externo, pages=["pliego"])


def _favorito(id_externo: str, organization_id: int | None = None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, user_id, id_externo, organization_id) "
            "VALUES ('alguien', NULL, %s, %s)",
            (id_externo, organization_id),
        )


def _oportunidad(id_externo: str, organization_id: int) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, status) "
            "VALUES (%s, %s, 'qualifying')",
            (organization_id, id_externo),
        )


def _organizacion(nombre: str, **ajustes: object) -> int:
    _, org_id = crear_usuario_con_organizacion(f"{nombre}@example.test")
    if ajustes:
        OrganizationRepository().update_settings(org_id, dict(ajustes))
    return org_id


def _fallida(licitacion_id: str, *, version: str = _VIGENTE, error: str = "boom") -> None:
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status="failed",
        extraction_version=version,
        model="m",
        facts=None,
        field_count=0,
        evidence_count=0,
        error_detail=error,
    )


def _cambian_los_documentos(licitacion_id: str) -> None:
    with connect() as c:
        c.execute(
            "UPDATE documentos SET updated_at = %s WHERE licitacion_id = %s",
            ((datetime.now(UTC) + timedelta(minutes=1)).isoformat(), licitacion_id),
        )


def _pendientes(**kwargs: object) -> list[str]:
    return TenderFactSheetsRepository().list_pending_licitaciones(
        extraction_version=_VIGENTE, limit=50, **kwargs
    )


def test_las_tres_colas_priorizan_antes_de_limitar(tmp_db):
    org = _organizacion("pliegos")
    orden = ["Z-PREPARANDO", "Y-OPORTUNIDAD", "X-REGLA", "B-ABIERTA", "A-ADJUDICADA"]
    docs = DocumentosRepository()
    for lic in orden:
        _sembrar(lic, estado="ADJ" if lic == "A-ADJUDICADA" else "PUB")
        docs.upsert_meta(
            lic, [DocumentoReferencia(tipo="technical", uri=f"https://example.test/{lic}-ppt.pdf")]
        )
    with connect() as c:
        for lic, estado in zip(orden[:2], ["preparing", "qualifying"], strict=True):
            c.execute(
                "INSERT INTO pursuits (organization_id, licitacion_id, status) VALUES (%s, %s, %s)",
                (org, lic, estado),
            )

    reglas = {"X-REGLA": {org}}
    for n in (1, 3, 4, 5):
        pendientes = docs.list_pendientes(n, casan_regla=reglas)
        assert [d["licitacion_id"] for d in pendientes] == orden[:n]
        extraidos = docs.list_extracted_without_chunks(n, casan_regla=reglas)
        assert [d["licitacion_id"] for d in extraidos] == orden[:n]
        fichas = TenderFactSheetsRepository().list_pending_licitaciones(
            extraction_version=_VIGENTE, limit=n, casan_regla=reglas
        )
        assert fichas == orden[:n]
    # Pasado ese puesto, lo cerrado no hace crecer el lote.
    assert _pendientes(casan_regla=reglas, max_cerradas=4) == orden[:4]
    assert _pendientes(casan_regla=reglas, max_cerradas=5) == orden


@pytest.mark.parametrize("volumen", ["regla_amplia", "favoritos", "oportunidades"])
def test_el_volumen_de_una_organizacion_no_saca_del_lote_a_las_demas(tmp_db, volumen):
    """Lo que buscan las dos sale una vez, en el turno de quien lo tiene más arriba."""
    una, org_una = crear_usuario_con_organizacion("una@example.test")
    otra, org_otra = crear_usuario_con_organizacion("otra@example.test")
    docs = DocumentosRepository()
    # Con el orden de siempre es el último en las tres colas: el más antiguo y el de id mayor.
    lics = ["Z-BACKUP", *(f"MUCHAS-{n}" for n in range(5))]
    for lic in lics:
        _sembrar(lic, titulo="Servicio de backup" if lic == "Z-BACKUP" else "Contrato")
        docs.upsert_meta(
            lic, [DocumentoReferencia(tipo="technical", uri=f"https://example.test/{lic}-ppt.pdf")]
        )
    if volumen == "regla_amplia":
        create_rule(una, WatchlistRule(), organization_id=org_una)
    for lic in lics[1:]:
        if volumen == "favoritos":
            _favorito(lic, org_una)
        elif volumen == "oportunidades":
            _oportunidad(lic, org_una)
    if volumen == "oportunidades":
        _oportunidad("Z-BACKUP", org_otra)
    else:
        create_rule(otra, WatchlistRule(keyword="backup"), organization_id=org_otra)

    casan = documentos_embeddings._abiertas_que_casan_reglas()
    colas = [
        [d["licitacion_id"] for d in docs.list_pendientes(limite, casan_regla=casan)]
        for limite in (2, 50)
    ]
    colas += [
        [d["licitacion_id"] for d in docs.list_extracted_without_chunks(limite, casan_regla=casan)]
        for limite in (2, 50)
    ]
    colas += [
        TenderFactSheetsRepository().list_pending_licitaciones(
            extraction_version=_VIGENTE, limit=limite, casan_regla=casan
        )
        for limite in (2, 50)
    ]
    for lote, entera in zip(colas[::2], colas[1::2], strict=True):
        assert "Z-BACKUP" in lote
        assert sorted(entera) == sorted(lics)


class TestReglasDeVigilancia:
    @pytest.fixture()
    def corpus(self, tmp_db):
        """Solo ``PRI-REGLA`` es abierta, en plazo y casa con «backup»."""
        _sembrar("PRI-OTRA", titulo="Suministro de mobiliario")
        _sembrar("PRI-REGLA", titulo="Servicio de backup gestionado")
        _sembrar("PRI-CERRADA", titulo="Backup ya adjudicado", estado="ADJ")
        _sembrar("PRI-VENCIDA", titulo="Backup con el plazo vencido", fecha_limite=_AYER)
        _sembrar("PRI-FAVORITA", titulo="Limpieza de oficinas")
        _favorito("PRI-FAVORITA")

    @pytest.mark.parametrize(
        ("keywords", "casan"),
        [
            ([], []),
            (["backup"], ["PRI-REGLA"]),
            (["backup", "gestionado"], ["PRI-REGLA"]),
        ],
        ids=["sin_reglas", "una_regla", "dos_reglas_se_unen_sin_repetir"],
    )
    def test_el_casado_es_abierta_con_plazo_y_el_predicado_de_la_regla(
        self, corpus, keywords, casan
    ):
        assert ids_abiertas_que_casan([WatchlistRule(keyword=k) for k in keywords]) == casan

    def test_un_predicado_repetido_se_evalua_una_vez(self, monkeypatch):
        """La alerta por defecto es la misma para cada usuario de la organización."""
        llamadas: list[object] = []

        def _ids(clausulas, *, limit):
            llamadas.append(clausulas)
            if len(llamadas) == 1:
                raise RuntimeError("la primera lectura falla")
            return [f"PRI-{len(llamadas)}"]

        monkeypatch.setattr(watchlist_rules, "ids_que_casan", _ids)

        ids = ids_abiertas_que_casan(
            [WatchlistRule(keyword=k) for k in ("Backup", "backup", "BACKUP", "cloud")]
        )

        # El fallo de la primera no descarta a su gemela; la tercera ya no consulta.
        assert ids == ["PRI-2", "PRI-3"]
        assert len(llamadas) == 3

    def test_estricta_propaga_la_regla_que_no_se_pudo_evaluar(self, monkeypatch):
        """«De mis alertas» no puede decir «nada por revisar» sobre una lectura fallida."""
        fallida = Mock(side_effect=RuntimeError("lectura fallida"))
        monkeypatch.setattr(watchlist_rules, "ids_que_casan", fallida)
        reglas = [WatchlistRule(keyword="backup")]

        assert ids_abiertas_que_casan(reglas) == []
        with pytest.raises(RuntimeError, match="lectura fallida"):
            ids_abiertas_que_casan(reglas, estricta=True)

    def test_lo_que_casa_va_tras_el_favorito_y_antes_del_resto(self, corpus):
        pendientes = _pendientes(casan_regla={"PRI-REGLA": {None}})

        assert pendientes[:2] == ["PRI-FAVORITA", "PRI-REGLA"]
        assert set(pendientes[2:]) == {"PRI-OTRA", "PRI-CERRADA", "PRI-VENCIDA"}

    def test_sin_casado_lo_abierto_va_por_id_y_antes_que_lo_cerrado(self, corpus):
        assert _pendientes() == [
            "PRI-FAVORITA",
            "PRI-OTRA",
            "PRI-REGLA",
            "PRI-CERRADA",
            "PRI-VENCIDA",
        ]

    def test_solo_cuentan_las_reglas_activas(self, corpus):
        user_id, org_id = crear_usuario_con_organizacion("ficha-reglas@example.test")
        create_rule(user_id, WatchlistRule(keyword="backup"), organization_id=org_id)
        create_rule(
            user_id, WatchlistRule(keyword="mobiliario", active=False), organization_id=org_id
        )

        assert [r.keyword for r in reglas_activas()] == ["backup"]
        assert ids_abiertas_que_casan() == ["PRI-REGLA"]

    def test_lo_que_casa_dice_de_que_organizaciones_son_las_reglas(self, corpus):
        """La misma regla en dos organizaciones es de las dos, aunque se evalúe una vez."""
        reglas = [
            WatchlistRule(keyword="backup", organization_id=1),
            WatchlistRule(keyword="backup", organization_id=2),
            WatchlistRule(keyword="mobiliario"),
        ]

        assert abiertas_por_organizacion(reglas) == {"PRI-REGLA": {1, 2}, "PRI-OTRA": {None}}


class TestEncajeTecnologico:
    @pytest.fixture(autouse=True)
    def corpus(self, tmp_db):
        _sembrar("ENC-SAP", tecnologia="SAP, ERP")
        _sembrar("ENC-ML", ml_tecnologias="CRM,SAP")
        _sembrar("ENC-OTRA", tecnologia="CRM")
        _sembrar("ENC-CERRADA", estado="ADJ", tecnologia="SAP")
        _sembrar("ENC-VENCIDA", fecha_limite=_AYER, tecnologia="SAP")

    def test_lo_que_encaja_va_antes_que_el_resto_de_lo_abierto(self):
        _organizacion("sap", tecnologias=["SAP"])

        pendientes = _pendientes()

        # Encaje por `tecnologia` y luego por `ml_tecnologias`; lo cerrado y lo
        # vencido van al final aunque sean SAP.
        assert pendientes[:3] == ["ENC-SAP", "ENC-ML", "ENC-OTRA"]
        assert set(pendientes[3:]) == {"ENC-CERRADA", "ENC-VENCIDA"}

    def test_sin_organizaciones_con_tecnologias_lo_abierto_va_por_su_orden(self):
        _organizacion("sin-tec", cpvs=["72"])

        assert _pendientes()[:3] == ["ENC-OTRA", "ENC-SAP", "ENC-ML"]

    def test_se_juntan_las_tecnologias_de_todas_las_organizaciones(self):
        _organizacion("crm", tecnologias=["CRM"])
        _organizacion("sap", tecnologias=["SAP"])

        assert _pendientes()[:3] == ["ENC-OTRA", "ENC-SAP", "ENC-ML"]

    def test_un_settings_json_corrupto_no_tumba_el_lote(self):
        rota = _organizacion("rota")
        with connect() as c:
            c.execute(
                "UPDATE organizations SET settings_json = %s WHERE id = %s",
                ('{"tecnologias": [', rota),
            )
        _organizacion("sap", tecnologias=["SAP"])

        assert _pendientes()[:3] == ["ENC-SAP", "ENC-ML", "ENC-OTRA"]


@pytest.mark.usefixtures("tmp_db")
class TestReintentosDeLasFallidas:
    def test_version_anterior_y_abierta_vuelve_una_vez(self):
        _sembrar("FAL")
        _fallida("FAL", version=_ANTERIOR, error="El extractor no devolvió un objeto JSON")
        assert _pendientes() == ["FAL"]

        _fallida("FAL", error="El extractor no devolvió un objeto JSON")
        assert _pendientes() == []

    def test_cerrada_no_vuelve_salvo_que_alguien_la_siga(self):
        for id_externo in ("FAL-CERRADA", "FAL-FAVORITA"):
            _sembrar(id_externo, estado="ADJ")
            _fallida(id_externo, version=_ANTERIOR)
        _favorito("FAL-FAVORITA")

        assert _pendientes() == ["FAL-FAVORITA"]

    def test_json_roto_con_la_version_vigente_no_se_repite(self):
        _sembrar("FAL")
        _fallida("FAL", error="Expecting ',' delimiter: line 5 column 6")

        assert _pendientes(ahora=datetime.now(UTC) + timedelta(days=30)) == []

    def test_fallo_del_proveedor_vuelve_tras_la_espera(self):
        _sembrar("FAL")
        _fallida("FAL", error=_ERROR_PROVEEDOR)

        assert _pendientes(reintento_dias=7) == []
        despues = datetime.now(UTC) + timedelta(days=8)
        assert _pendientes(reintento_dias=7, ahora=despues) == ["FAL"]

    def test_fallo_de_documentos_espera_a_que_cambien(self):
        _sembrar("FAL")
        # Versión anterior a propósito: un bump no arregla un pliego que falta.
        _fallida("FAL", version=_ANTERIOR, error=_ERROR_SIN_PLIEGO)
        assert _pendientes() == []

        _cambian_los_documentos("FAL")
        assert _pendientes() == ["FAL"]

    def test_las_fallidas_van_tras_las_nunca_intentadas_de_su_nivel(self):
        _sembrar("FAL-VIEJA")
        _sembrar("NUEVA")
        _fallida("FAL-VIEJA", version=_ANTERIOR)

        assert _pendientes() == ["NUEVA", "FAL-VIEJA"]


@pytest.mark.usefixtures("tmp_db")
class TestTopeDeIntentos:
    """``attempts`` (v187): tope explícito de fallos seguidos."""

    @staticmethod
    def _con_tres_fallos(**fallo: str) -> None:
        _sembrar("TOPE")
        for _ in range(3):
            _fallida("TOPE", **fallo)

    @staticmethod
    def _intentos() -> int:
        with connect() as c:
            return int(c.execute("SELECT attempts FROM tender_fact_sheets").fetchone()[0])

    def test_cada_fallo_suma_y_una_ficha_extraida_lo_pone_a_cero(self):
        self._con_tres_fallos()
        assert self._intentos() == 3

        TenderFactSheetsRepository().upsert(
            licitacion_id="TOPE",
            status="extracted",
            extraction_version=_VIGENTE,
            model="m",
            facts={},
            field_count=0,
            evidence_count=0,
        )
        assert self._intentos() == 0

    def test_los_reintentos_de_la_cola_cuentan_como_un_solo_fallo(self, monkeypatch):
        """Un proveedor caído dos minutos no puede dejar la ficha sin más noches."""
        from services import jobs
        from services.rag import fact_sheet as fs

        monkeypatch.setenv("JOBS_MAX_INTENTOS", "3")
        monkeypatch.setattr("services.jobs.jobs_backoff_base_segundos", lambda: 0)
        _sembrar("TOPE")
        job_id = jobs.enqueue(jobs.TIPO_FICHA_PLIEGO, {"licitacion_id": "TOPE", "model": "m"})

        with patch.object(
            fs, "_extraer_de_seleccion", side_effect=fs.RespuestaVaciaError("respuesta vacía")
        ) as extraer:
            while jobs.procesar_uno("test") is not None:
                pass

        final = jobs.obtener(job_id)
        assert final is not None and final.estado == "failed"
        assert extraer.call_count == 3
        assert self._intentos() == 1

    def test_al_llegar_al_tope_el_proveedor_ya_no_se_reintenta(self):
        self._con_tres_fallos(error=_ERROR_PROVEEDOR)
        despues = datetime.now(UTC) + timedelta(days=8)

        assert _pendientes(reintento_dias=7, ahora=despues, max_intentos=4) == ["TOPE"]
        assert _pendientes(reintento_dias=7, ahora=despues, max_intentos=3) == []

    def test_al_llegar_al_tope_tampoco_entra_por_version(self):
        self._con_tres_fallos(version=_ANTERIOR)

        assert _pendientes(max_intentos=3) == []

    @pytest.mark.parametrize("error", [_ERROR_PROVEEDOR, "boom"], ids=["proveedor", "json-roto"])
    def test_un_cambio_en_los_documentos_salta_el_tope(self, error):
        """Un pliego corregido es información nueva, falle por lo que falle."""
        self._con_tres_fallos(error=error)
        assert _pendientes(max_intentos=3) == []

        _cambian_los_documentos("TOPE")
        assert _pendientes(max_intentos=3) == ["TOPE"]
