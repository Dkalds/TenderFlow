"""Tests para dashboard/normalize.py — normalización de empresas y NIFs."""

from __future__ import annotations

import pytest

from services.normalization import normalize_company, normalize_nif, parse_ute_members


class TestNormalizeCompany:
    # ── Eliminación de sufijos societarios ──────────────────────────────
    def test_elimina_sa(self):
        assert normalize_company("Empresa Ejemplo, S.A.") == "EMPRESA EJEMPLO"

    def test_elimina_sl(self):
        assert normalize_company("Tech Solutions S.L.") == "TECH SOLUTIONS"

    def test_elimina_sau(self):
        assert normalize_company("Holding Group, S.A.U.") == "HOLDING GROUP"

    def test_elimina_slu(self):
        assert normalize_company("Digital S.L.U.") == "DIGITAL"

    def test_elimina_sociedad_anonima(self):
        result = normalize_company("Constructora SOCIEDAD ANÓNIMA")
        assert "SOCIEDAD" not in result
        assert "ANONIMA" not in result

    def test_elimina_gmbh(self):
        assert normalize_company("SAP Deutschland GmbH") == "SAP DEUTSCHLAND"

    def test_elimina_ltd(self):
        assert normalize_company("Oracle Ltd") == "ORACLE"

    # ── Normalización de tildes y mayúsculas ─────────────────────────────
    def test_mayusculas(self):
        result = normalize_company("empresa ejemplo")
        assert result == result.upper()

    def test_sin_tildes(self):
        result = normalize_company("Información y Tecnología")
        assert "Á" not in result
        assert "ó" not in result

    # ── Deduplicación: misma empresa, variantes distintas ───────────────
    def test_misma_empresa_variantes(self):
        assert normalize_company("IBM España, S.A.") == normalize_company("IBM ESPAÑA SA")

    def test_misma_empresa_con_y_sin_puntos(self):
        assert normalize_company("Accenture S.L.") == normalize_company("Accenture SL")

    # ── Entradas inválidas ───────────────────────────────────────────────
    def test_none_devuelve_none(self):
        assert normalize_company(None) is None

    def test_string_vacio_devuelve_none(self):
        assert normalize_company("") is None

    def test_solo_sufijo_devuelve_none(self):
        # Una empresa que es solo "S.A." debería resultar en None o vacío
        result = normalize_company("S.A.")
        assert result is None or result == ""

    def test_no_string_devuelve_none(self):
        assert normalize_company(123) is None  # type: ignore[arg-type]


class TestNormalizeNif:
    # ── Normalización básica ─────────────────────────────────────────────
    def test_elimina_espacios(self):
        assert normalize_nif("A 12345678") == "A12345678"  # pragma: allowlist secret

    def test_elimina_guiones(self):
        assert normalize_nif("A-12345678") == "A12345678"  # pragma: allowlist secret

    def test_elimina_puntos(self):
        assert normalize_nif("A.12345678") == "A12345678"  # pragma: allowlist secret

    def test_mayusculas(self):
        assert normalize_nif("a12345678") == "A12345678"  # pragma: allowlist secret

    def test_combina_transformaciones(self):
        assert normalize_nif(" a-123.456-78 ") == "A12345678"  # pragma: allowlist secret

    # ── Consistencia: mismos NIF, distintos formatos ─────────────────────
    def test_mismo_nif_formatos_distintos(self):
        assert normalize_nif("B-12345678") == normalize_nif(
            "B 12345678"
        )  # pragma: allowlist secret

    # ── Entradas inválidas ───────────────────────────────────────────────
    def test_none_devuelve_none(self):
        assert normalize_nif(None) is None

    def test_vacio_devuelve_none(self):
        assert normalize_nif("") is None

    def test_solo_separadores_devuelve_none(self):
        assert normalize_nif("- . -") is None


class TestParseUteMembers:
    def test_no_es_ute(self):
        assert parse_ute_members("Empresa Ejemplo, S.A.") == []

    def test_none(self):
        assert parse_ute_members(None) == []

    def test_un_nombre_que_empieza_por_ute_no_es_una_ute(self):
        """«UTECO…» no lleva el prefijo UTE: se leía como una UTE de dos miembros."""
        assert parse_ute_members("UTECO SERVICIOS Y SISTEMAS SL") == []
        assert parse_ute_members("Utek, S.L.") == []

    def test_ute_con_puntos_y_sin_espacio_sigue_siendo_ute(self):
        assert parse_ute_members("U.T.E.SEIDOR SL - SBS SEIDOR SL") == ["SEIDOR", "SBS SEIDOR"]

    def test_ute_dos_miembros_guion(self):
        assert parse_ute_members("UTE SEIDOR SOLUTIONS SL - SBS SEIDOR SL") == [
            "SEIDOR SOLUTIONS",
            "SBS SEIDOR",
        ]

    def test_ute_puntos(self):
        assert parse_ute_members("U.T.E. NTT DATA SPAIN, S.L.U. - NTT DATA SPAIN INFRA S.L.U.") == [
            "NTT DATA SPAIN",
            "NTT DATA SPAIN INFRA",
        ]

    def test_ute_compacto_guion(self):
        # Sin espacios alrededor del guion no se puede separar con seguridad
        # (podría ser un nombre tipo "Coca-Cola"); se devuelve como un único miembro.
        assert parse_ute_members("UTE ZEUS-EXETECO") == ["ZEUS EXETECO"]

    def test_ute_con_lote_paren(self):
        members = parse_ute_members("Ute Vass T4s (L5 Sda 25/2022)")
        assert members and all("(" not in m for m in members)

    def test_ute_y_separador(self):
        assert parse_ute_members("UTE Capgemini Y Babel") == ["CAPGEMINI", "BABEL"]

    def test_dedupe(self):
        assert parse_ute_members("UTE EMPRESA - EMPRESA SA") == ["EMPRESA"]


class TestFoldText:
    def test_strips_accents_and_case(self):
        from services.normalization import fold_text

        assert fold_text("Informática") == "informatica"
        assert fold_text("INFORMÁTICA") == fold_text("informatica")

    def test_enie(self):
        from services.normalization import fold_text

        assert fold_text("Señalización") == "senalizacion"

    def test_plain_ascii_unchanged(self):
        from services.normalization import fold_text

        assert fold_text("c++") == "c++"


# ── Bordes que destapó el muestreo de mutación (2026-12) ─────────────────────


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Consultores Asociados S.A.S.", "CONSULTORES ASOCIADOS"),
        ("Abogados Reunidos S.L.P.", "ABOGADOS REUNIDOS"),
        ("Nueva Empresa S.L.N.E.", "NUEVA EMPRESA"),
        ("Arquitectos S.C.P.", "ARQUITECTOS"),
        ("Asesores Fiscales S.C.", "ASESORES FISCALES"),
        ("Agraria del Valle S.Coop.", "AGRARIA DEL VALLE"),
        ("Distribuciones Norte Sociedad Limitada", "DISTRIBUCIONES NORTE"),
        ("Lácteos del Sur Sociedad Cooperativa", "LACTEOS DEL SUR"),
        ("Seguros Generales Compañía", "SEGUROS GENERALES"),
        ("Cloud Services LLC", "CLOUD SERVICES"),
        ("Oracle Inc", "ORACLE"),
        ("Siemens AG", "SIEMENS"),
        ("Atos BV", "ATOS"),
        ("Philips N.V.", "PHILIPS"),
        ("Obras del Puerto UTE", "OBRAS DEL PUERTO"),
    ],
)
def test_cada_sufijo_societario_se_quita(nombre, esperado):
    """Dos grafías de la misma empresa tienen que caer en el mismo competidor."""
    assert normalize_company(nombre) == esperado


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Informática   El  Corte Inglés, S.A.", "INFORMATICA EL CORTE INGLES"),
        # El «;» no se quita en la primera pasada: el S.L. aparece al quitar la puntuación.
        ("Tecnologías Avanzadas S.L.;", "TECNOLOGIAS AVANZADAS"),
        # Las X del principio y del final son letras del nombre, no puntuación.
        ("Xerox España S.A.", "XEROX ESPANA"),
        ("Fénix S.L.", "FENIX"),
    ],
)
def test_la_normalizacion_no_deja_restos_ni_come_letras(nombre, esperado):
    assert normalize_company(nombre) == esperado


def test_un_nif_que_no_es_texto_es_none():
    assert normalize_nif(12345678) is None  # type: ignore[arg-type]  # llega de una columna mal tipada


@pytest.mark.parametrize(
    ("nombre", "miembros"),
    [
        ("XEROX SA - BETA SL UTE", ["XEROX", "BETA"]),
        ("UTE XEROX SA - BETA SL (Lote 3)", ["XEROX", "BETA"]),
        ("UTE ALFA SL - FENIX SA (Expte. 12/2026)", ["ALFA", "FENIX"]),
    ],
)
def test_ute_con_el_sufijo_al_final_o_con_parentesis(nombre, miembros):
    assert parse_ute_members(nombre) == miembros


def test_un_nombre_de_ute_que_no_es_texto_no_tiene_miembros():
    assert parse_ute_members(123) == []  # type: ignore[arg-type]  # llega de una columna mal tipada
