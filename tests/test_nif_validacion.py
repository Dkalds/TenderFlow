"""Validación de NIF español con letra de control.

Los valores válidos están **calculados** con las reglas oficiales (DNI/NIE: letra =
tabla[n % 23]; CIF: Orden EHA/451/2008), no copiados de personas reales.
"""

from __future__ import annotations

import pytest

from services.normalization import (
    clasificar_nif,
    nif_de_relleno,
    nif_espanol_malformado,
    normalize_nif,
)
from shared.normalization import sin_nif


@pytest.mark.parametrize(
    ("valor", "tipo", "malformado"),
    [
        ("12345678Z", "dni", False),  # pragma: allowlist secret
        ("00000000T", "dni", False),  # pragma: allowlist secret
        ("99999999R", "dni", False),  # pragma: allowlist secret
        ("12.345.678-Z", "dni", False),  # con separadores  # pragma: allowlist secret
        ("12345678z", "dni", False),  # minúscula  # pragma: allowlist secret
        ("X1234567L", "nie", False),  # pragma: allowlist secret
        ("Y7654321G", "nie", False),  # pragma: allowlist secret
        ("Z0000001Y", "nie", False),  # pragma: allowlist secret
        ("B12345674", "cif", False),  # B: control dígito  # pragma: allowlist secret
        ("A58431057", "cif", False),  # pragma: allowlist secret
        ("A00000000", "cif", False),  # pragma: allowlist secret
        ("Q2826000H", "cif", False),  # Q: control letra  # pragma: allowlist secret
        ("S2826000H", "cif", False),  # pragma: allowlist secret
        ("P2800000H", "cif", False),  # pragma: allowlist secret
        ("N0012345E", "cif", False),  # pragma: allowlist secret
        ("W8765432C", "cif", False),  # pragma: allowlist secret
        ("G12345674", "cif", False),  # G admite los dos  # pragma: allowlist secret
        ("G1234567D", "cif", False),  # pragma: allowlist secret
        ("b-12.345.674", "cif", False),  # con separadores  # pragma: allowlist secret
        ("12345678A", "invalido", True),  # letra de DNI  # pragma: allowlist secret
        ("X1234567A", "invalido", True),  # letra de NIE  # pragma: allowlist secret
        ("B12345678", "invalido", True),  # control de CIF  # pragma: allowlist secret
        ("B1234567D", "invalido", True),  # B exige dígito  # pragma: allowlist secret
        ("Q28260008", "invalido", True),  # Q exige letra  # pragma: allowlist secret
        ("A5843105G", "invalido", True),  # A exige dígito  # pragma: allowlist secret
        # Un id extranjero no es un NIF, pero tampoco una errata: se conserva opaco.
        ("ESB12345674", "extranjero", False),  # IVA con país  # pragma: allowlist secret
        ("DE123456789", "extranjero", False),  # pragma: allowlist secret
        ("FR12345678901", "extranjero", False),  # pragma: allowlist secret
        ("1234567", "extranjero", False),  # corto para cualquier forma española
        ("ABCDEFGHI", "extranjero", False),
    ],
)
def test_clasificar_nif(valor: str, tipo: str, malformado: bool) -> None:
    assert clasificar_nif(valor) == tipo
    assert nif_espanol_malformado(valor) is malformado


@pytest.mark.parametrize("valor", [None, "", "   ", "-.-"])
def test_vacio_es_invalido_pero_no_malformado(valor: str | None) -> None:
    assert normalize_nif(valor) is None
    assert clasificar_nif(valor) == "invalido"
    assert not nif_espanol_malformado(valor)


# Los valores de relleno son los medidos en adjudicaciones.
@pytest.mark.parametrize(
    ("valor", "relleno"),
    [
        ("0", True),
        ("000000000", True),
        ("999999999", True),
        ("N/A", True),
        ("n/a", True),
        ("NULL", True),
        ("*****0413**", True),
        ("B12****74", True),
        (None, False),
        ("", False),
        ("-", False),  # ya lo vacía normalize_nif
        ("12345678Z", False),  # pragma: allowlist secret
        ("00000000T", False),  # DNI con letra válida  # pragma: allowlist secret
        ("B12345674", False),  # pragma: allowlist secret
        ("SE556677889901", False),  # pragma: allowlist secret
        ("1000000", False),
    ],
)
def test_relleno_y_enmascarado_no_identifican_a_nadie(valor: str | None, relleno: bool) -> None:
    assert nif_de_relleno(valor) is relleno


@pytest.mark.parametrize(
    ("escrito", "limpio"),
    [
        ("María Ejemplo 12345678Z", "María Ejemplo"),  # pragma: allowlist secret
        ("María Ejemplo - 12.345.678-Z", "María Ejemplo"),
        ("María Ejemplo 1.234.567-L", "María Ejemplo"),
        ("12345678 Z María Ejemplo", "María Ejemplo"),
        ("María Ejemplo (NIF: 12345678z)", "María Ejemplo"),  # pragma: allowlist secret
        ("María Ejemplo, con D.N.I. nº 12.345.678 - Z", "María Ejemplo"),
        ("María Ejemplo, N.I.E. X-1.234.567-L", "María Ejemplo"),
        ("Alfa Sistemas, S.L. (B12345674)", "Alfa Sistemas, S.L."),  # pragma: allowlist secret
        ("Alfa Sistemas, S.L. CIF B-12.345.674", "Alfa Sistemas, S.L."),
        ("Ayto. de Ejemplo ESP2800000H", "Ayto. de Ejemplo"),  # pragma: allowlist secret
        # Los socios de una UTE siguen separados.
        ("UTE Alfa B12345674 - Beta (A58431057)", "UTE Alfa - Beta"),  # pragma: allowlist secret
        ("B12345674", ""),  # pragma: allowlist secret
        # Nada de esto es un NIF, y el nombre queda igual.
        ("Transportes 2000, S.L.", "Transportes 2000, S.L."),
        ("A-7 Obras (Grupo A)", "A-7 Obras (Grupo A)"),
        (
            "Alfa 1.234.567 y Beta 12.345.678 a la baja",
            "Alfa 1.234.567 y Beta 12.345.678 a la baja",
        ),
        ("-Alfa-", "-Alfa-"),
    ],
)
def test_sin_nif_deja_solo_el_nombre(escrito: str, limpio: str) -> None:
    assert sin_nif(escrito) == limpio
