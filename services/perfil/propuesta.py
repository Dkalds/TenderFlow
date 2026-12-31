"""Un perfil sacado de los contratos públicos que una empresa ha ganado."""

from __future__ import annotations

from collections import Counter

import numpy as np

from db.repositories.empresas import EmpresasReadRepository
from db.repositories.mercado import ContratoDeEmpresa, alcance_sql, contratos_de_empresa
from services.analytics.para_ti import con_terminos
from services.classification import cpv_nombre
from services.perfil.modelos import (
    ComunidadDeContratos,
    CpvDeContratos,
    PalabraDeContratos,
    PropuestaDePerfil,
)
from services.perfil.vocabulario import PRODUCTOS, VOCABULARIO, paso_por_debajo, paso_por_encima
from shared.cpv import cpv4

_MAX_PALABRAS = 9
_MAX_CPVS = 4
_MAX_COMUNIDADES = 8
#: Se marcan los CPV que cubren al menos esta parte de sus contratos, y dos como mucho.
_PARTE_CPV = 0.1
_CPVS_MARCADOS = 2
#: Una comunidad con menos de esta parte de sus contratos se ofrece sin marcar.
_PARTE_COMUNIDAD = 0.05
#: Con menos importes publicados que estos, un rango diría más de lo que se sabe.
_MIN_IMPORTES = 5


def proponer(empresa_id: int) -> PropuestaDePerfil | None:
    """El perfil que dicen sus contratos de tecnología; ``None`` si la empresa no existe."""
    empresa = EmpresasReadRepository().get_empresa(empresa_id)
    if empresa is None:
        return None
    contratos = contratos_de_empresa(
        alcance_sql(universo="technology_observed", empresa_id=empresa_id)
    )
    minimo, maximo = _rango(contratos)
    anios = [int(c["fecha"][:4]) for c in contratos if c["fecha"]]
    return PropuestaDePerfil(
        empresa=empresa["nombre_canonico"],
        contratos=len(contratos),
        importe_adjudicado=sum(c["adjudicado"] for c in contratos),
        organismos=len({c["organo_contratacion"] for c in contratos if c["organo_contratacion"]}),
        desde=min(anios, default=None),
        palabras=_palabras(contratos),
        cpvs=_cpvs(contratos),
        comunidades=_comunidades(contratos),
        importe_min=minimo,
        importe_max=maximo,
    )


def _palabras(contratos: list[ContratoDeEmpresa]) -> list[PalabraDeContratos]:
    """Las del vocabulario que llevan sus títulos.

    Se marcan los productos, que dicen por sí solos a qué se dedica. Las de trabajo
    («mantenimiento», «suministro») traerían de todo: solo se marca la más repetida, y
    cuando no hay ningún producto.
    """
    cuentas = con_terminos([c["titulo"] or "" for c in contratos], VOCABULARIO).sum(axis=0)
    orden = [k for k in np.argsort(-cuentas, kind="stable").tolist() if cuentas[k] > 0]
    productos = [k for k in orden if VOCABULARIO[k] in PRODUCTOS]
    marcadas = productos or orden[:1]
    # Los productos primero: si no caben todas, se cae una palabra amplia.
    elegidas = [*productos, *(k for k in orden if k not in productos)][:_MAX_PALABRAS]
    return [
        PalabraDeContratos(termino=VOCABULARIO[k], contratos=int(cuentas[k]), marcada=k in marcadas)
        for k in elegidas
    ]


def _cpvs(contratos: list[ContratoDeEmpresa]) -> list[CpvDeContratos]:
    """Las clases de sus contratos; una división entera («72000000») no distingue nada."""
    clases = Counter(
        clase
        for c in contratos
        if (clase := cpv4(c["cpv"])) is not None and not clase.endswith("00")
    )
    return [
        CpvDeContratos(
            codigo=f"{clase}0000",
            nombre=cpv_nombre(f"{clase}0000"),
            contratos=n,
            marcada=puesto < _CPVS_MARCADOS and n >= len(contratos) * _PARTE_CPV,
        )
        for puesto, (clase, n) in enumerate(clases.most_common(_MAX_CPVS))
    ]


def _comunidades(contratos: list[ContratoDeEmpresa]) -> list[ComunidadDeContratos]:
    cuentas = Counter(c["ccaa"] for c in contratos if c["ccaa"])
    return [
        ComunidadDeContratos(ccaa=ccaa, contratos=n, marcada=n >= len(contratos) * _PARTE_COMUNIDAD)
        for ccaa, n in cuentas.most_common(_MAX_COMUNIDADES)
    ]


def _rango(contratos: list[ContratoDeEmpresa]) -> tuple[float | None, float | None]:
    """Del percentil 10 al 90 de lo que licitaban, en los escalones de la pantalla."""
    importes = [c["presupuesto"] for c in contratos if c["presupuesto"]]
    if len(importes) < _MIN_IMPORTES:
        return None, None
    bajo, alto = np.percentile(importes, [10, 90]).tolist()
    return paso_por_debajo(bajo), paso_por_encima(alto)
