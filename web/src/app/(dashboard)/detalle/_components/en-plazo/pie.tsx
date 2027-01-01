"use client";

import Link from "next/link";
import { EnlaceIr, PanelEmpty } from "@/components/console/panel";
import { Button, buttonVariants } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { hrefHistorico } from "@/lib/enlaces-licitaciones";
import { formatNumber } from "@/lib/utils";
import { SHORTCUTS } from "../detalle-columnas";
import { avisoDeCerradas, paramsComunes } from "../../_lib/en-plazo/estado";
import { pasa, puestos, SIN_FILTROS, sinPuesto, type Filtros } from "../../_lib/en-plazo/filtros";
import { escribirFiltros } from "../../_lib/en-plazo/filtros-url";
import { cuantas as contar } from "../../_lib/en-plazo/orden";
import { quitarEnPalabras } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { enfocarTitular, useTrozos } from "./titular";

/** Debajo de la lista: hasta dónde llega, de cuándo es y dónde están las que ya cerraron. */
export function PieEnPlazo({ mesa, visibles, cuantas }: { mesa: Mesa; visibles: number; cuantas: number }) {
  const { relative } = useDataFreshness();
  // Con la lista vacía ya lo dice el vacío, junto a su propio enlace.
  const aviso = cuantas > 0 && avisoDeCerradas(mesa.estado.filtros, mesa.comunidadDe);
  return (
    <footer className="text-tf-meta text-muted-foreground border-divider bg-background flex flex-none flex-wrap items-center gap-x-4 gap-y-1 border-t px-4 py-2 md:px-6">
      <span className="tf-tnum">
        {/* Agrupada, una licitación con dos tecnologías sale en dos grupos: «del 1 al 58 de 42» no querría decir nada. */}
        {mesa.buscando
          ? "Buscando…"
          : mesa.estado.grupo || visibles >= cuantas
            ? `${formatNumber(cuantas)} en la lista`
            : `Las ${formatNumber(visibles)} primeras de ${formatNumber(cuantas)}`}
      </span>
      {relative && <span>Actualizado {relative}</span>}
      <EnlaceIr href={hrefHistorico(paramsComunes(mesa.estado.filtros, mesa.comunidadDe))}>
        Buscar también en las cerradas
      </EnlaceIr>
      {aviso && <span>{aviso}</span>}
      <span className="ml-auto flex items-center gap-3 max-lg:hidden">
        {[...SHORTCUTS, { key: "?", label: "ayuda" }].map(({ key, label }) => (
          <span key={label} className="flex items-center gap-1">
            <Kbd>{key}</Kbd> {label}
          </span>
        ))}
      </span>
    </footer>
  );
}

/** De estos filtros, los que sabe guardar un aviso (el formulario de Mi Watchlist). */
const DE_UN_AVISO = new Set(["q", "tecnologia", "ccaa", "provincia", "procedimiento", "importe_min", "importe_max"]);

const ALTO_MOVIL = "max-md:h-11";

/** Ninguna casa: se dice qué filtro quitar y cuántas saldrían, y se ofrece un aviso o mirar en las cerradas. */
export function VacioEnPlazo({ mesa }: { mesa: Mesa }) {
  const { filtros, todas, filas } = mesa;
  const { data: meta } = useMetaFilters();
  const filtrar = (nuevos: Filtros) => {
    enfocarTitular();
    mesa.filtrar(nuevos);
  };
  const salidas = useTrozos(mesa)
    .map((trozo) => {
      const resto = sinPuesto(filtros, trozo);
      const buscado = trozo.de === "q" || trozo.de === "etiqueta";
      // La búsqueda ha fallado y `filas` está sin ella: cuántas saldrían no se sabe, pero si ni así hay, ninguna.
      if (mesa.volverABuscar) return { trozo, n: filas.some((fila) => pasa(fila, resto)) ? null : 0 };
      // Con texto y etiqueta a la vez el servidor dice cuáles cumplen los dos: cuántas
      // quedan con uno solo no se sabe sin volver a preguntar, y se ofrece sin cifra.
      if (buscado && filtros.q && filtros.etiqueta) return { trozo, n: null };
      // `filas` son las que casan con el texto o la etiqueta: quitarlo las recupera todas.
      return { trozo, n: (buscado ? todas : filas).filter((fila) => pasa(fila, resto)).length };
    })
    .filter(({ n }) => n !== 0);
  const comunes = paramsComunes(mesa.estado.filtros, mesa.comunidadDe);
  // Un aviso admite un valor por criterio, y no lo excluido ni el Score: si algo se quedara fuera, avisaría de otra cosa.
  const escritos = Object.values(escribirFiltros(mesa.estado.filtros)).filter(Boolean);
  // Las provincias que sabe vigilar son las del catálogo: «Madrid» o «Valencia» las pide por su comunidad.
  const vigilable = !comunes.provincia || meta?.provincia?.some(({ nombre }) => nombre === comunes.provincia);
  const avisable =
    vigilable &&
    escritos.length === Object.keys(comunes).length &&
    Object.entries(comunes).every(([param, valor]) => DE_UN_AVISO.has(param) && !valor.includes(","));
  if (puestos(filtros).length === 0) {
    return (
      <PanelEmpty
        className="py-16"
        title="Hoy no hay ninguna licitación abierta"
        action={
          <Link href={hrefHistorico({})} className={buttonVariants({ variant: "outline", size: "sm" })}>
            Ver las cerradas
          </Link>
        }
      />
    );
  }
  return (
    <PanelEmpty
      className="py-16"
      title="Ninguna licitación abierta cumple todo eso"
      hint={
        [
          salidas.some(({ n }) => n) && "Quitando uno de los filtros sí hay.",
          avisoDeCerradas(mesa.estado.filtros, mesa.comunidadDe),
        ]
          .filter(Boolean)
          .join(" ") || undefined
      }
      action={
        <div className="flex flex-wrap justify-center gap-2">
          {salidas.map(({ trozo, n }) => (
            <Button
              key={`${trozo.de}-${trozo.fuera ?? false}`}
              variant="outline"
              size="sm"
              className={ALTO_MOVIL}
              // De los puestos, no de `filtros`: sin Score calculado, ese filtro no está ahí y se perdería.
              onClick={() => filtrar(sinPuesto(mesa.estado.filtros, trozo))}
            >
              {quitarEnPalabras(trozo)}
              {n != null && <span className="text-primary">{contar(n)}</span>}
            </Button>
          ))}
          <Button variant="outline" size="sm" className={ALTO_MOVIL} onClick={() => filtrar(SIN_FILTROS)}>
            Quitar todos los filtros
          </Button>
          {avisable && (
            <Link
              href={`/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(comunes))}`}
              className={buttonVariants({ variant: "outline", size: "sm", className: ALTO_MOVIL })}
            >
              Avísame cuando salga una
            </Link>
          )}
          <Link
            href={hrefHistorico(comunes)}
            className={buttonVariants({ variant: "outline", size: "sm", className: ALTO_MOVIL })}
          >
            Buscar en las cerradas
          </Link>
        </div>
      }
    />
  );
}
