"""Todos los órganos de contratación, se sigan o no."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from shared.dto.cuentas import (
    BloqueOportunidadesCuenta,
    BloqueVencimientosCuenta,
    CuentaObjetivo,
)

OrdenOrganos = Literal["nombre", "licitaciones", "importe", "abiertas", "vencen", "publicacion"]


class OrganoFila(BaseModel):
    """Un órgano con las cifras de sus licitaciones."""

    model_config = ConfigDict(extra="forbid")

    #: Como más veces lo escribe la fuente.
    organo: str
    #: Plegado: el mismo que ``CuentaOrgano.organo_norm``, con el que se cruza si se sigue.
    organo_norm: str
    ccaa: str | None
    licitaciones: int
    #: ``None`` si ninguna de sus licitaciones trae importe.
    importe: float | None
    #: Con el plazo de ofertas abierto hoy.
    abiertas: int
    #: Contratos que acaban en los próximos 12 meses.
    vencen: int
    ultima_publicacion: str | None


class RepartoOrganos(BaseModel):
    """Cuánto se concentra lo publicado. Los porcentajes son ``None`` sin nada que repartir."""

    model_config = ConfigDict(extra="forbid")

    organos: int
    licitaciones: int
    importe: float
    #: % de las licitaciones que reúnen los diez que más publican.
    top10_licitaciones: float | None
    #: % del importe que reúnen los diez con más importe, que no son los mismos diez.
    top10_importe: float | None


class OrganoCifras(BaseModel):
    """Un órgano en su ficha."""

    model_config = ConfigDict(extra="forbid")

    organo: str
    organo_norm: str
    #: El ``CuentaOrgano.id``, para quitarlo de su cliente. ``None`` si nadie lo sigue.
    cuenta_organo_id: int | None
    ccaa: str | None
    abiertas: int
    vencen: int
    licitaciones: int
    importe: float | None
    #: % de sus licitaciones que tienen adjudicatario. ``None`` sin licitaciones.
    adjudicadas_pct: float | None
    #: Mediana de días entre publicar y adjudicar. ``None`` sin fechas que restar.
    dias_adjudicar: float | None


class PagoAdministracion(BaseModel):
    """Periodo medio de pago a proveedores que Hacienda publica de una administración.

    Es de toda la entidad que nombra, no de un órgano suyo ni de un contrato. Los días
    corren desde que aprueba la certificación o la conformidad con lo entregado y, solo si no
    hay ese trámite, desde que registra la factura (RD 635/2014, art. 5). Pondera también lo
    que aún no ha pagado.
    """

    model_config = ConfigDict(extra="forbid")

    administracion: str
    dias: float
    #: Mes del dato, ``AAAA-MM``.
    periodo: str
    fuente_url: str


class PlazoOrgano(BaseModel):
    """Una licitación abierta cuyo plazo de ofertas cierra en los próximos 12 meses."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    titulo: str
    organo: str
    importe: float | None
    fecha: str


class FichaOrgano(BaseModel):
    """Un órgano, o el cliente entero si es de uno. Las cifras van por órgano, sin sumar."""

    model_config = ConfigDict(extra="forbid")

    nombre: str
    #: ``None`` si tu organización no lo sigue.
    cuenta: CuentaObjetivo | None
    organos: list[OrganoCifras]
    #: Uno por administración, sin repetir. Vacío si de ninguna consta.
    pagos: list[PagoAdministracion]
    plazos: list[PlazoOrgano]
    vencimientos: BloqueVencimientosCuenta
    oportunidades: BloqueOportunidadesCuenta
