"use client";

import Link from "next/link";
import { PanelEmpty } from "@/components/console/panel";
import { Button, buttonVariants } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { formatNumber } from "@/lib/utils";
import { paramsComunes } from "../../_lib/en-plazo/estado";
import { pasa, puestos, SIN_FILTROS, sinPuesto, type Filtros } from "../../_lib/en-plazo/filtros";
import { escribirFiltros } from "../../_lib/en-plazo/filtros-url";
import { cuantas as contar } from "../../_lib/en-plazo/orden";
import { NOMBRE_PLAZO, quitarEnPalabras } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { enfocarTitular, useTrozos } from "./titular";

const ATAJOS = [
  { key: "J K", label: "recorrer" },
  { key: "⏎", label: "abrir ficha" },
  { key: "S", label: "seguir" },
  { key: "Esc", label: "cerrar" },
  { key: "?", label: "ayuda" },
];

/** Debajo de la lista: hasta dónde llega y de cuándo es. */
export function PieEnPlazo({ mesa, visibles, cuantas }: { mesa: Mesa; visibles: number; cuantas: number }) {
  const { relative } = useDataFreshness();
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
      {/* El estado `AGR`: avisos que agrupan contratos ya celebrados y nunca se pudieron licitar. */}
      {mesa.estado.plazo !== "abiertas" && <span>Sin las publicaciones agregadas de Cataluña</span>}
      {/* Ni se puede ofertar ya ni consta que se haya dejado de poder: por eso suman más que abiertas y cerradas. */}
      {mesa.estado.plazo === "todas" && <span>Con anuncios previos y las sin plazo</span>}
      <span className="ml-auto flex items-center gap-3 max-lg:hidden">
        {ATAJOS.map(({ key, label }) => (
          <span key={label} className="flex items-center gap-1">
            <Kbd>{key}</Kbd> {label}
          </span>
        ))}
      </span>
    </footer>
  );
}

/** De estos filtros, los que sabe guardar un aviso (el formulario de Mi Watchlist). */
const DE_UN_AVISO = new Set([
  "q",
  "tecnologia",
  "ccaa",
  "provincia",
  "procedimiento",
  "importe_min",
  "importe_max",
  "ofertas_max",
]);

const ALTO_MOVIL = "max-md:h-11";

/** Ninguna casa: se dice qué filtro quitar y cuántas saldrían, y se ofrece un aviso o mirar en todas. */
export function VacioEnPlazo({ mesa }: { mesa: Mesa }) {
  const { filtros, todas, filas } = mesa;
  const { plazo } = mesa.estado;
  const { data: meta } = useMetaFilters();
  const filtrar = (nuevos: Filtros, enOtro?: Plazo) => {
    enfocarTitular();
    mesa.filtrar(nuevos, enOtro);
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
  const puestosEnUrl = escribirFiltros(mesa.estado.filtros);
  const escritos = Object.values(puestosEnUrl).filter(Boolean);
  // Las ofertas esperadas no van con los comunes: en el formulario se llaman de otra manera.
  const { esperadas_max } = puestosEnUrl;
  const delAviso: Record<string, string> = esperadas_max ? { ...comunes, ofertas_max: esperadas_max } : comunes;
  // Las provincias que sabe vigilar son las del catálogo: «Madrid» o «Valencia» las pide por su comunidad.
  const vigilable = !comunes.provincia || meta?.provincia?.some(({ nombre }) => nombre === comunes.provincia);
  const avisable =
    vigilable &&
    // De un negociado sin publicidad no se estiman ofertas: el aviso de los dos no llegaría nunca.
    !(esperadas_max && comunes.procedimiento === "3") &&
    escritos.length === Object.keys(delAviso).length &&
    Object.entries(delAviso).every(([param, valor]) => DE_UN_AVISO.has(param) && !valor.includes(","));
  if (puestos(filtros).length === 0) {
    return (
      <PanelEmpty
        className="py-16"
        title={`${plazo === "abiertas" ? "Hoy no" : "No"} hay ninguna ${NOMBRE_PLAZO[plazo][0]}`}
        action={
          plazo !== "todas" && (
            <Button
              variant="outline"
              size="sm"
              className={ALTO_MOVIL}
              onClick={() => filtrar(mesa.estado.filtros, "todas")}
            >
              Ver todas
            </Button>
          )
        }
      />
    );
  }
  return (
    <PanelEmpty
      className="py-16"
      title={`Ninguna ${NOMBRE_PLAZO[plazo][0]} cumple todo eso`}
      hint={salidas.some(({ n }) => n) ? "Quitando uno de los filtros sí hay." : undefined}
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
              href={`/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(delAviso))}`}
              className={buttonVariants({ variant: "outline", size: "sm", className: ALTO_MOVIL })}
            >
              Avísame cuando salga una
            </Link>
          )}
          {plazo !== "todas" && (
            <Button
              variant="outline"
              size="sm"
              className={ALTO_MOVIL}
              onClick={() => filtrar(mesa.estado.filtros, "todas")}
            >
              Buscar en todas
            </Button>
          )}
        </div>
      }
    />
  );
}
