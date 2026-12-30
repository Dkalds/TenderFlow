"""Normalización de empresas, NIF, miembros de UTE y texto (``services/normalization``)."""

from __future__ import annotations

import pytest

from services.normalization import fold_text, normalize_company, normalize_nif, parse_ute_members


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Empresa Ejemplo, S.A.", "EMPRESA EJEMPLO"),
        ("Tech Solutions S.L.", "TECH SOLUTIONS"),
        ("Holding Group, S.A.U.", "HOLDING GROUP"),
        ("Digital S.L.U.", "DIGITAL"),
        ("Constructora SOCIEDAD ANÓNIMA", "CONSTRUCTORA"),
        ("SAP Deutschland GmbH", "SAP DEUTSCHLAND"),
        ("Oracle Ltd", "ORACLE"),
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
        # La misma empresa, con y sin puntos en el sufijo.
        ("IBM España, S.A.", "IBM ESPANA"),
        ("IBM ESPAÑA SA", "IBM ESPANA"),
        ("Accenture S.L.", "ACCENTURE"),
        ("Accenture SL", "ACCENTURE"),
    ],
)
def test_cada_sufijo_societario_se_quita(nombre, esperado):
    """Dos grafías de la misma empresa tienen que caer en el mismo competidor."""
    assert normalize_company(nombre) == esperado


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("empresa ejemplo", "EMPRESA EJEMPLO"),
        ("Información y Tecnología", "INFORMACION Y TECNOLOGIA"),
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


# El número llega de una columna mal tipada.
@pytest.mark.parametrize("valor", [None, "", "S.A.", 123])
def test_un_nombre_sin_contenido_es_none(valor):
    assert normalize_company(valor) is None


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("A 12345678", "A12345678"),  # pragma: allowlist secret
        ("A-12345678", "A12345678"),  # pragma: allowlist secret
        ("A.12345678", "A12345678"),  # pragma: allowlist secret
        ("a12345678", "A12345678"),  # pragma: allowlist secret
        (" a-123.456-78 ", "A12345678"),  # pragma: allowlist secret
        # Normaliza, no valida: ni el control incorrecto ni un id extranjero se rechazan.
        ("b-12.345.678", "B12345678"),  # pragma: allowlist secret
        ("DE 123 456 789", "DE123456789"),  # pragma: allowlist secret
        (None, None),
        ("", None),
        ("- . -", None),
        (12345678, None),
    ],
)
def test_normalize_nif(valor, esperado):
    assert normalize_nif(valor) == esperado


@pytest.mark.parametrize(
    ("nombre", "miembros"),
    [
        ("Empresa Ejemplo, S.A.", []),
        # «UTECO…» no lleva el prefijo UTE.
        ("UTECO SERVICIOS Y SISTEMAS SL", []),
        ("Utek, S.L.", []),
        (None, []),
        (123, []),
        ("U.T.E.SEIDOR SL - SBS SEIDOR SL", ["SEIDOR", "SBS SEIDOR"]),
        ("UTE SEIDOR SOLUTIONS SL - SBS SEIDOR SL", ["SEIDOR SOLUTIONS", "SBS SEIDOR"]),
        (
            "U.T.E. NTT DATA SPAIN, S.L.U. - NTT DATA SPAIN INFRA S.L.U.",
            ["NTT DATA SPAIN", "NTT DATA SPAIN INFRA"],
        ),
        # Sin espacios alrededor, el guion puede ser del nombre («Coca-Cola»).
        ("UTE ZEUS-EXETECO", ["ZEUS EXETECO"]),
        ("UTE Capgemini Y Babel", ["CAPGEMINI", "BABEL"]),
        ("UTE EMPRESA - EMPRESA SA", ["EMPRESA"]),
        ("XEROX SA - BETA SL UTE", ["XEROX", "BETA"]),
        ("UTE XEROX SA - BETA SL (Lote 3)", ["XEROX", "BETA"]),
        ("UTE ALFA SL - FENIX SA (Expte. 12/2026)", ["ALFA", "FENIX"]),
        ("Ute Vass T4s (L5 Sda 25/2022)", ["VASS T4S"]),
    ],
)
def test_parse_ute_members(nombre, miembros):
    assert parse_ute_members(nombre) == miembros


@pytest.mark.parametrize(
    ("texto", "plegado"),
    [
        ("Informática", "informatica"),
        ("INFORMÁTICA", "informatica"),
        ("Señalización", "senalizacion"),
        ("c++", "c++"),
    ],
)
def test_fold_text(texto, plegado):
    assert fold_text(texto) == plegado
