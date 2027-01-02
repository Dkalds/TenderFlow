"""El segmento de una regla de seguimiento, aplicado a contratos que vencen.

Una regla (``services/watchlist_rules.py``) describe un mercado: tecnología,
CCAA, CPV, órgano, importe. Vale para las licitaciones nuevas y también para los
contratos de ese mercado que se acaban, que es lo que lee
``services/avisos_renovacion_segmento.py`` y lo que filtra la pantalla de
Renovaciones. Las dos usan esta clase, así que el enlace del aviso enseña los
contratos de los que habla.

**Mismos criterios, no otros.** Las condiciones salen de
``watchlist_rules.clausulas_criterios``, la función de la vista previa y de las
alertas de la regla. Cambia una sola cosa: el importe se compara con el de la
**adjudicación** (sin IVA), que es el del contrato que vence, y no con el
presupuesto de licitación.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from urllib.parse import urlencode

from sqlalchemy import and_, or_

from db.repositories.licitaciones.filtros import Clausula
from db.repositories.renovaciones import casan_con_segmentos
from db.sql_fragments import en_provincias_sql
from db.terminos_busqueda import a_core, plegar
from services.watchlist_rules import WatchlistRule, clausulas_criterios
from shared.geo import PROVINCIAS
from shared.numeric import formatear_euros

#: Criterios de una regla que no significan nada en un contrato ya adjudicado y
#: se ignoran al buscar vencimientos: el plazo mínimo y el cierre son de la
#: presentación de ofertas, que ya acabó, la banda es del Radar, que solo
#: puntúa lo que sigue abierto, y las ofertas esperadas son las de antes de saber
#: cuántas llegaron. Una regla que **solo** tenga estos no vigila ningún segmento.
#: Con ``solo_relanzadas`` tampoco, tenga lo que tenga: quien pide solo eso no ha
#: pedido contratos que vencen.
# shortcut: `excluir_organos` y `excluir_cpvs` no filtran avisos de renovaciones
# hasta añadir parámetros de exclusión a la pestaña Renovaciones de la Agenda.
CRITERIOS_SIN_SEGMENTO: frozenset[str] = frozenset(
    {
        "plazo_min_dias",
        "cierre_desde",
        "cierre_hasta",
        "banda_min",
        "max_ofertas_esperadas",
        "excluir_organos",
        "excluir_cpvs",
        "solo_relanzadas",
    }
)

#: Segmentos por consulta: acota la sentencia, no el trabajo.
SEGMENTOS_POR_CONSULTA = 20

#: ``provincia`` → la clave del catálogo que casa con lo escrito («avila» → «Ávila»).
_PROVINCIA_POR_NOMBRE = {plegar(nombre): nombre for nombre in PROVINCIAS}


@dataclass(frozen=True)
class Segmento:
    """Criterios de mercado. Dentro de un campo es «o»; entre campos, «y»."""

    q: str | None = None
    cpv: str | None = None
    organo: str | None = None
    tipo_contrato: str | None = None
    ccaas: tuple[str, ...] = ()
    tecnologias: tuple[str, ...] = ()
    provincias: tuple[str, ...] = ()
    procedimientos: tuple[str, ...] = ()
    #: Sobre el importe de **adjudicación**, sin IVA.
    min_importe: float | None = None
    max_importe: float | None = None

    @classmethod
    def de_regla(cls, regla: WatchlistRule) -> Segmento:
        """El segmento de una regla, sin :data:`CRITERIOS_SIN_SEGMENTO`."""

        def _uno(valor: str | None) -> tuple[str, ...]:
            return (valor,) if valor else ()

        if regla.solo_relanzadas:
            return cls()
        cpvs = regla.cpvs_efectivos
        return cls(
            q=regla.keyword or None,
            cpv=cpvs[0] if len(cpvs) == 1 else None,
            organo=regla.organo or None,
            tipo_contrato=regla.tipo_contrato or None,
            ccaas=regla.ccaas_efectivas,
            tecnologias=regla.tecnologias_efectivas,
            provincias=regla.provincias_efectivas,
            procedimientos=_uno(regla.procedimiento),
            min_importe=regla.min_importe,
            max_importe=regla.max_importe,
        )

    def clausulas(self) -> list[Clausula]:
        """Las condiciones sobre ``licitaciones``, sin las de importe."""
        campos: tuple[tuple[str, Sequence[str]], ...] = (
            ("keyword", (self.q,) if self.q else ()),
            ("cpv", (self.cpv,) if self.cpv else ()),
            ("organo", (self.organo,) if self.organo else ()),
            ("tipo_contrato", (self.tipo_contrato,) if self.tipo_contrato else ()),
            ("ccaa", self.ccaas),
            ("tecnologia", self.tecnologias),
            ("provincia", self.provincias),
            ("procedimiento", self.procedimientos),
        )
        partes: list[Clausula] = []
        for campo, valores in campos:
            opciones = [and_(*c) for v in valores if (c := _de_un_criterio(campo, v))]
            if opciones:
                partes.append(or_(*opciones))
        return partes

    @property
    def vacio(self) -> bool:
        """Sin nada que acote: casaría con todos los contratos.

        Se mira la condición y no el campo: un órgano escrito solo con palabras
        que la normalización retira no filtra nada aunque esté relleno.
        """
        return self.min_importe is None and self.max_importe is None and not self.clausulas()

    def en_importe(self, importe: float | None) -> bool:
        """El filtro de importe de la pantalla: sin importe publicado no se cumple ninguno.

        Un 0 es «no informado» y no cumple un máximo (``db.sql_fragments.importe_hasta_sql``).
        """
        if self.min_importe is None and self.max_importe is None:
            return True
        if importe is None:
            return False
        return (self.min_importe is None or importe >= self.min_importe) and (
            self.max_importe is None or 0 < importe <= self.max_importe
        )

    @property
    def sin_tecnologias(self) -> Segmento:
        """El mismo sin tecnología, para quien la filtra por su cuenta."""
        return replace(self, tecnologias=())

    def describir(self) -> str:
        """Cómo se llama el segmento de una regla que no tiene nombre."""
        partes = [
            f"«{self.q}»" if self.q else "",
            *self.tecnologias,
            f"CPV {self.cpv}" if self.cpv else "",
            self.organo or "",
            *self.provincias,
            *self.ccaas,
            f"desde {formatear_euros(self.min_importe)}" if self.min_importe is not None else "",
            f"hasta {formatear_euros(self.max_importe)}" if self.max_importe is not None else "",
        ]
        return " · ".join(p for p in partes if p) or "tu regla"

    def ruta(self, *, meses: int) -> str:
        """La pestaña Renovaciones de la Agenda con este segmento ya filtrado.

        Los nombres son los que lee el cliente: los del ámbito
        (``web/src/lib/filter-params.ts``) y, para lo que el ámbito no tiene,
        los propios de la vista (``mi-pipeline/_hooks/use-renovaciones.ts``).
        Sin los que están en prórroga: el aviso habla de los que van a acabar.
        """
        consulta: dict[str, str] = {
            "vista": "renovaciones",
            "meses": str(meses),
            "en_prorroga": "0",
        }
        valores: dict[str, str | None] = {
            "q": self.q,
            "tecnologia": ",".join(self.tecnologias),
            "ccaa": ",".join(self.ccaas),
            "provincia": ",".join(self.provincias),
            "procedimiento": ",".join(self.procedimientos),
            "importe_min": _numero(self.min_importe),
            "importe_max": _numero(self.max_importe),
            "cpv": self.cpv,
            "organo": self.organo,
            "tipo_contrato": self.tipo_contrato,
        }
        consulta.update({clave: valor for clave, valor in valores.items() if valor})
        return f"/mi-pipeline?{urlencode(consulta)}"


def contratos_por_segmento(
    segmentos: Sequence[Segmento], ids: Sequence[str]
) -> dict[Segmento, set[str]]:
    """Qué contratos de ``ids`` casan con cada segmento, sin mirar el importe."""
    distintos = list(dict.fromkeys(segmentos))
    casan = casan_por_tandas([s.clausulas() for s in distintos], ids)
    return dict(zip(distintos, casan, strict=True))


def casan_por_tandas(segmentos: Sequence[Sequence[Clausula]], ids: Sequence[str]) -> list[set[str]]:
    """``casan_con_segmentos``, de :data:`SEGMENTOS_POR_CONSULTA` en fondo."""
    return [
        casados
        for i in range(0, len(segmentos), SEGMENTOS_POR_CONSULTA)
        for casados in casan_con_segmentos(segmentos[i : i + SEGMENTOS_POR_CONSULTA], ids)
    ]


def _numero(valor: float | None) -> str | None:
    return None if valor is None else f"{valor:.2f}".rstrip("0").rstrip(".")


def _de_un_criterio(campo: str, valor: str) -> list[Clausula]:
    """Las condiciones de una regla que solo tuviera ``campo``."""
    if campo == "provincia":
        conocida = _PROVINCIA_POR_NOMBRE.get(plegar(valor))
        if conocida is None:
            # El ámbito de la barra deja escribirla a mano y el catálogo no
            # tiene las de comunidades de una sola provincia («Madrid»): se
            # busca como en el listado.
            return [a_core(*en_provincias_sql("licitaciones.", [valor]))]
        valor = conocida
    return clausulas_criterios(WatchlistRule.model_validate({campo: valor}))
