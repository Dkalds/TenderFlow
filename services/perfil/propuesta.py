"""Un perfil sacado de los contratos públicos que una empresa ha ganado."""

from __future__ import annotations

import re
from collections import Counter

import numpy as np

from config.keywords import TECHNOLOGY_KEYWORDS
from db.repositories.busqueda import BusquedaRepository
from db.repositories.certificados_ens import CertificadoEns, vigentes
from db.repositories.empresas import EmpresasReadRepository
from db.repositories.mercado import ContratoDeEmpresa, alcance_sql, contratos_de_empresa
from services import referencias_sugeridas
from services.analytics.para_ti import con_terminos
from services.classification import cpv_nombre
from services.normas import NIVELES_ENS
from services.perfil.modelos import (
    ComunidadDeContratos,
    CpvDeContratos,
    PalabraDeContratos,
    PropuestaDePerfil,
    TecnologiaDeContratos,
)
from services.perfil.vocabulario import PRODUCTOS, VOCABULARIO, paso_por_debajo, paso_por_encima
from shared.cpv import cpv4
from shared.dates import hoy_peninsular
from shared.dto import OrganizationCertification, OrganizationReferencia
from shared.normalization import fold_text, nif_identificador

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


def proponer_por_nif(nif: str) -> PropuestaDePerfil | None:
    """La de la empresa con ese NIF, con su ENS y su domicilio si están en el registro del CCN.

    ``None`` si no es un NIF o no está ni en nuestros contratos ni en el registro.
    """
    limpio = nif_identificador(nif)
    if limpio is None:
        return None
    empresa = BusquedaRepository().empresa_por_nif(limpio)
    propuesta = proponer(empresa["id"]) if empresa else None
    certificados = vigentes(limpio, hoy_peninsular())
    if not certificados:
        return propuesta
    # Recortados a lo que admite una organización: uno más largo haría fallar el alta entera.
    propuesta = propuesta or _propuesta(certificados[0].nombre[:200].strip(), limpio, [])
    return propuesta.model_copy(
        update={
            "certificaciones": _certificaciones(certificados),
            "domicilio": _domicilio(certificados[0]),
        }
    )


def _certificaciones(certificados: list[CertificadoEns]) -> list[OrganizationCertification]:
    """Uno por categoría, de más a menos: el primero de cada una es el que más dura."""
    return [
        OrganizationCertification(
            nombre=f"ENS, categoría {NIVELES_ENS[nivel]}", vigente_hasta=suyo.caduca_en
        )
        for nivel, categoria in ((3, "ALTA"), (2, "MEDIA"), (1, "BASICA"))
        if (suyo := next((c for c in certificados if c.categoria == categoria), None))
    ]


def _domicilio(certificado: CertificadoEns) -> str | None:
    """Con la localidad detrás, si la dirección no la lleva ya."""
    domicilio, localidad = certificado.domicilio, certificado.localidad
    if domicilio is None:
        return None
    if localidad and not re.search(rf"\b{re.escape(fold_text(localidad))}\b", fold_text(domicilio)):
        domicilio = f"{domicilio.rstrip(' ,.')}, {localidad}"
    return domicilio[:300]


def proponer(empresa_id: int) -> PropuestaDePerfil | None:
    """El perfil que dicen sus contratos de tecnología; ``None`` si la empresa no existe."""
    empresa = EmpresasReadRepository().get_empresa(empresa_id)
    if empresa is None:
        return None
    contratos = contratos_de_empresa(
        alcance_sql(universo="technology_observed", empresa_id=empresa_id)
    )
    return _propuesta(empresa["nombre_canonico"], empresa["nif_canonico"], contratos)


def _propuesta(
    nombre: str, nif: str | None, contratos: list[ContratoDeEmpresa]
) -> PropuestaDePerfil:
    minimo, maximo = _rango(contratos)
    anios = [int(c["fecha"][:4]) for c in contratos if c["fecha"]]
    return PropuestaDePerfil(
        empresa=nombre,
        nif=nif,
        contratos=len(contratos),
        importe_adjudicado=sum(c["adjudicado"] for c in contratos),
        organismos=len({c["organo_contratacion"] for c in contratos if c["organo_contratacion"]}),
        desde=min(anios, default=None),
        tecnologias=_tecnologias(contratos),
        palabras=_palabras(contratos),
        cpvs=_cpvs(contratos),
        comunidades=_comunidades(contratos),
        importe_min=minimo,
        importe_max=maximo,
        es_pyme=_es_pyme(contratos),
        referencias=_referencias(contratos),
        certificaciones=[],
        domicilio=None,
    )


def _tecnologias(contratos: list[ContratoDeEmpresa]) -> list[TecnologiaDeContratos]:
    """Sin las que ya no están en el diccionario: los ajustes rechazan la lista que lleve una."""
    cuentas = Counter(
        codigo
        for c in contratos
        for codigo in {t.strip() for t in (c["tecnologia"] or "").split(",")}
        if codigo in TECHNOLOGY_KEYWORDS
    )
    return [
        TecnologiaDeContratos(tecnologia=codigo, contratos=n)
        for codigo, n in sorted(cuentas.items(), key=lambda par: (-par[1], par[0]))
    ]


def _es_pyme(contratos: list[ContratoDeEmpresa]) -> bool | None:
    """Manda el más reciente: entre contratos se contradicen, y una empresa crece."""
    lo_dicen = [c for c in contratos if c["es_pyme"] is not None]
    if not lo_dicen:
        return None
    return bool(max(lo_dicen, key=lambda c: c["fecha_pyme"] or "")["es_pyme"])


def _referencias(contratos: list[ContratoDeEmpresa]) -> list[OrganizationReferencia]:
    hoy = hoy_peninsular()
    desde, hasta = referencias_sugeridas.inicio_del_plazo(hoy), hoy.isoformat()
    recientes = [
        c
        for c in contratos
        if c["organo_contratacion"] and c["fecha"] and desde <= c["fecha"][:10] <= hasta
    ]
    return referencias_sugeridas.proponer(
        [
            {
                "licitacion_id": c["id_externo"],
                "organo": c["organo_contratacion"],
                "fecha_adjudicacion": c["fecha"],
                # La consulta suma: 0 es que no se publicó ningún importe.
                "importe_adjudicado": c["adjudicado"] or None,
                "tecnologia": (c["tecnologia"] or "").split(",")[0],
            }
            for c in sorted(recientes, key=lambda c: (-c["adjudicado"], c["id_externo"]))
        ],
        [],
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
