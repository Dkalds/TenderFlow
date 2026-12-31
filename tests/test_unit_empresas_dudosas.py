"""Las reglas que deciden si dos adjudicatarios son la misma empresa.

Todos los nombres y NIF son inventados.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from db.empresas import CandidataEmpresa
from services.empresas_dudosas import (
    Fichas,
    agrupar_nombres,
    decidir,
    ficha_mezclada,
    grupos_de_la_ficha,
)
from shared.normalization import (
    nif_compatible,
    nif_identificador,
    normalize_company,
    tiene_forma_juridica,
)

SL = "B12345674"
SA_MISMOS_DIGITOS = "A12345674"
OTRA_SL = "B11111119"
DNI = "12345678Z"
PERSONA = "Lucía Ejemplo Prueba"


def ficha(
    nombre: str, nif: str | None = None, *variantes: tuple[str, str | None], id_: int = 1
) -> CandidataEmpresa:
    propias = variantes or ((normalize_company(nombre), nif),)
    return CandidataEmpresa(id_, nombre, nif, set(propias))


def decide(nombre: str, nif: str | None, candidata: CandidataEmpresa) -> tuple[bool, str] | None:
    decision = decidir(nombre, normalize_company(nombre), nif, candidata)
    return None if decision is None else (decision.unir, decision.regla)


@pytest.mark.parametrize(
    ("nombre", "nif", "candidata", "esperado"),
    [
        # (a) Dos NIF completos, válidos y distintos.
        ("Acme SL", SL, ficha("Acme SL", OTRA_SL), (False, "nif_distinto")),
        ("Acme SL", SL, ficha("Acme SL", SL), (True, "mismo_nif")),
        ("Acme SL", f"ES{SL}", ficha("Acme SL", SL), (True, "mismo_nif")),
        # Una SA que pasó a SL conserva los dígitos.
        ("Acme SL", SL, ficha("Acme SA", SA_MISMOS_DIGITOS), (True, "nif_compatible")),
        # (b) Mismo nombre y máscara que no contradice.
        (PERSONA, "***4567**", ficha(PERSONA, DNI), (True, "nif_compatible")),
        (PERSONA, DNI, ficha(PERSONA, "***4567**"), (True, "nif_compatible")),
        ("Acme SL", "****4567*", ficha("Acme SL", SL), (True, "nif_compatible")),
        # Dos máscaras de distinta longitud que enseñan las mismas cifras.
        (PERSONA, "***4567**", ficha(PERSONA, "*****4567**"), (True, "nif_compatible")),
        # Mismas cifras en otra posición del NIF completo: no es él.
        (PERSONA, "****4567*", ficha(PERSONA, DNI), (False, "nif_incompatible")),
        # (c) La máscara no casa: solo se unen dos sociedades.
        ("Acme SL", "***9999**", ficha("Acme SL", SL), (True, "misma_sociedad")),
        (PERSONA, "***9999**", ficha(PERSONA, DNI), (False, "nif_incompatible")),
        (PERSONA, "***9999**", ficha(PERSONA, "***4567**"), (False, "nif_incompatible")),
        # Con el nombre igual y sociedad solo por un lado, se separa.
        ("Acme", "***9999**", ficha("Acme SL", SL), (False, "nif_incompatible")),
        # Un DNI desmiente la forma jurídica del nombre.
        ("Acme SL", DNI, ficha("Acme SL", "***9999**"), (False, "nif_incompatible")),
        # Sin NIF en un lado decide el nombre, como siempre.
        ("Acme SL", None, ficha("Acme SL", SL), (True, "sin_nif")),
        ("Acme SL", "0", ficha("Acme SL", SL), (True, "sin_nif")),
        ("Acme SL", SL, ficha("Acme SL"), (True, "sin_nif")),
        # Un código que no es un NIF es como no traerlo, en cualquiera de los lados.
        ("Acme SL", "ORG0002", ficha("Acme SL", SL), (True, "sin_nif")),
        ("Acme SL", SL, ficha("Acme SL", "US"), (True, "sin_nif")),
        # Una persona con NIF y una ficha que no tiene ninguno: puede ser otra.
        (PERSONA, None, ficha(PERSONA), (True, "sin_nif")),
        (PERSONA, DNI, ficha(PERSONA), (False, "sin_nif")),
        (PERSONA, "***4567**", ficha(PERSONA), (False, "sin_nif")),
        ("Acme SL", "***4567**", ficha("Acme SL"), (True, "sin_nif")),
        # El NIF ya es variante de la ficha, con el nombre que sea.
        ("Beta Dos SL", SL, ficha("Beta SL", OTRA_SL, ("BETA UNOS", SL)), (True, "mismo_nif")),
        # Otro nombre no se une nunca, ni con las cifras coincidiendo.
        ("Otra Persona Distinta", "***4567**", ficha(PERSONA, DNI), (False, "nombre_distinto")),
    ],
)
def test_reglas_en_orden(
    nombre: str, nif: str | None, candidata: CandidataEmpresa, esperado: tuple[bool, str]
) -> None:
    assert decide(nombre, nif, candidata) == esperado


@pytest.mark.parametrize("guardado", [SL, f"ES{SL}"])
@pytest.mark.parametrize("nif", [SL, f"ES{SL}"])
def test_el_prefijo_de_pais_no_hace_otro_nif(nif: str, guardado: str) -> None:
    con_otro_nombre = ficha("Beta SL", OTRA_SL, ("BETA UNOS", guardado))
    assert decide("Beta Dos SL", nif, con_otro_nombre) == (True, "mismo_nif")


@pytest.mark.parametrize("nif_del_alias", [SL, "***9999*", None])
def test_un_alias_ajeno_a_la_ficha_no_une_a_dos_sociedades(nif_del_alias: str | None) -> None:
    """Un nombre puede estar en una ficha con NIF bueno solo porque la fuente lo publicó mal."""
    con_ajeno = ficha("Acme Fluidos SL", SL, ("ACME FLUIDOS", SL), ("ZETA MEDIA", nif_del_alias))
    assert decide("Zeta Media Inc.", "***0217**", con_ajeno) == (False, "nif_incompatible")
    # Separada, la siguiente vez gana su propia ficha.
    propia = ficha("Zeta Media Inc.", None, ("ZETA MEDIA", "***0217**"), id_=2)
    elegida = Fichas([con_ajeno, propia]).elegir("Zeta Media Inc", "ZETA MEDIA", "*****8430**")
    assert elegida is not None
    assert elegida[0] == 2
    assert elegida[1] is not None
    assert elegida[1].unir


def test_entre_homonimas_con_el_mismo_indicio_gana_la_que_se_llama_asi() -> None:
    ajena = ficha("Acme Fluidos SL", SL, ("ACME FLUIDOS", SL), ("ZETA MEDIA", SL))
    propia = ficha("Zeta Media Inc.", None, ("ZETA MEDIA", "***0217**"), id_=2)
    elegida = Fichas([ajena, propia]).elegir("Zeta Media Inc.", "ZETA MEDIA", None)
    assert elegida is not None
    assert elegida[0] == 2


def test_un_alias_mas_largo_o_mas_corto_que_el_nombre_si_es_suyo() -> None:
    for propio, otro in (("Zeta", "Zeta Ireland Operations Ltd"), ("Zeta Pty Ltd", "Zeta SL")):
        candidata = ficha(
            propio, SL, (normalize_company(propio), SL), (normalize_company(otro), SL)
        )
        assert decide(otro, "***9999**", candidata) == (True, "misma_sociedad")


def test_una_ficha_mezclada_no_sirve_para_comparar() -> None:
    mezcla = ficha(
        PERSONA,
        "***4567**",
        (normalize_company(PERSONA), "***4567**"),
        ("MARCOS MUESTRA GARCIA", "***4567**"),
    )
    assert ficha_mezclada(mezcla)
    assert decide(PERSONA, "***4567**", mezcla) is None
    # Quien no se llama como nadie de ella no tiene que esperar.
    assert decide("Otra Persona Distinta", "***4567**", mezcla) == (False, "nombre_distinto")


def test_una_ficha_con_variantes_de_un_solo_nombre_no_esta_mezclada() -> None:
    misma = ficha(
        PERSONA,
        "***4567**",
        ("LUCIA EJEMPLO PRUEBA", "***4567**"),
        ("EJEMPLO PRUEBA LUCIA", "***4567**"),
        ("LUCIA EJEMPLO PRUEVA", "***4567**"),
    )
    assert not ficha_mezclada(misma)
    # Con el NIF bueno, juntar nombres distintos es legítimo: cambió de denominación.
    assert not ficha_mezclada(ficha("Acme SL", SL, ("ACME", SL), ("NOMBRE NUEVO", SL)))


def test_un_nif_completo_compartido_junta_nombres_que_no_se_parecen() -> None:
    f = ficha("Acme SL", "0", ("ACME", SL), ("NOMBRE NUEVO", SL), ("TERCERA", None))
    assert sorted(sorted(g) for g in grupos_de_la_ficha(f)) == [
        ["ACME", "NOMBRE NUEVO"],
        ["TERCERA"],
    ]


@pytest.mark.parametrize(
    ("a", "b", "esperado"),
    [
        ("***4567**", "12345678Z", True),
        ("***4568**", "12345678Z", False),
        ("***4567**", "****4567*", False),  # misma longitud, posiciones distintas
        ("**45*****", "12345678Z", False),  # dos cifras no dicen nada
        ("*********", "12345678Z", False),
        ("*****78Z", "12345678Z", False),  # longitud distinta: no se sabe la posición
        ("12345678Z", "12345678Z", True),
        ("12345678Z", "B12345674", False),
    ],
)
def test_nif_compatible(a: str, b: str, esperado: bool) -> None:
    assert nif_compatible(a, b) is esperado
    assert nif_compatible(b, a) is esperado


def test_agrupar_nombres_une_en_cadena() -> None:
    grupos = agrupar_nombres(["ANA PEREZ LOPEZ", "PEREZ LOPEZ ANA", "MARCOS MUESTRA GARCIA"])
    assert sorted(map(sorted, grupos)) == [
        ["ANA PEREZ LOPEZ", "PEREZ LOPEZ ANA"],
        ["MARCOS MUESTRA GARCIA"],
    ]


def test_entre_homonimas_gana_la_del_mejor_indicio_y_esperar_va_antes_que_separar() -> None:
    alias = normalize_company(PERSONA)
    ajena = ficha(PERSONA, "***9999**", id_=1)
    propia = ficha(PERSONA, DNI, id_=2)
    mezcla = ficha(PERSONA, "0", (alias, "0"), ("MARCOS MUESTRA GARCIA", "0"), id_=3)

    elegida = Fichas([ajena, propia, mezcla]).elegir(PERSONA, alias, "***4567**")
    assert elegida is not None and elegida[1] is not None
    assert (elegida[0], elegida[1].regla) == (2, "nif_compatible")
    assert Fichas([ajena, mezcla]).elegir(PERSONA, alias, "***4567**") == (3, None)
    assert Fichas([ajena]).elegir("Nadie", "NADIE", None) is None


@pytest.mark.parametrize(
    ("nombre", "esperado"),
    [
        ("Acme S.L.", True),
        ("ACME, SOCIEDAD LIMITADA", True),
        ("Acme GmbH", True),
        ("Lucía Ejemplo Prueba", False),
        ("", False),
        (None, False),
    ],
)
def test_forma_juridica(nombre: str | None, esperado: bool) -> None:
    assert tiene_forma_juridica(nombre) is esperado


def test_nif_identificador_solo_devuelve_claves() -> None:
    assert nif_identificador("b-12345674") == SL
    assert nif_identificador("PT123456789") == "PT123456789"
    assert nif_identificador(f"es-{SL}") == SL
    # Solo se quita el prefijo de un NIF español entero.
    assert nif_identificador("ESG12345678") == "ESG12345678"
    for no_es_clave in (None, "", "0", "***4567**", "G12345678", "ORG0002", "US2", "PIAI"):
        assert nif_identificador(no_es_clave) is None


@pytest.mark.parametrize("workflow", ["scrape-daily", "scrape-bulk"])
def test_el_interruptor_llega_a_la_ingesta_solo_si_la_variable_existe(workflow: str) -> None:
    pasos = [
        paso
        for job in _workflow(workflow)["jobs"].values()
        for paso in job.get("steps", [])
        if paso.get("name") == "Exportar overrides de repositorio definidos"
    ]
    assert pasos
    for paso in pasos:
        for nombre in (
            "EMPRESAS_DUDOSAS_AUTO",
            "EMPRESAS_DUDOSAS_BUDGET_S",
            "DEDUPE_REVISION_BUDGET_S",
            "ORGANOS_REVISION_BUDGET_S",
            "REPORTES_DATO_BUDGET_S",
            "LLM_CONSENSO_ENABLED",
            "TECNOLOGIAS_AUTO_ENABLED",
            "DLQ_DESCARTE_DIAS",
        ):
            assert paso["env"][f"IN_{nombre}"] == f"${{{{ vars.{nombre} }}}}"
        # El script de verdad: la definida se exporta; la vacía deja el default del código.
        salida = subprocess.run(
            ["bash", "-c", paso["run"]],
            env={
                "GITHUB_ENV": "/dev/stdout",
                "IN_EMPRESAS_DUDOSAS_AUTO": "false",
                "IN_DLQ_DESCARTE_DIAS": "",
            },
            capture_output=True,
            text=True,
            check=True,
        )
        assert salida.stdout == "EMPRESAS_DUDOSAS_AUTO=false\n"


def test_el_interruptor_llega_a_las_operaciones_manuales_y_a_los_reprocesos() -> None:
    for env in (
        _workflow("operaciones-datos")["env"],
        _workflow("reprocesos")["jobs"]["reprocesos"]["env"],
        _workflow("relectura-pscp")["jobs"]["relectura"]["env"],
    ):
        assert env["EMPRESAS_DUDOSAS_AUTO"] == "${{ vars.EMPRESAS_DUDOSAS_AUTO != 'false' }}"


def _workflow(nombre: str) -> dict[str, Any]:
    ruta = Path(__file__).parent.parent / ".github" / "workflows" / f"{nombre}.yml"
    datos: dict[str, Any] = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    return datos
