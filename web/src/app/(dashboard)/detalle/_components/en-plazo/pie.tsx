"use client";

import Link from "next/link";
import { EnlaceIr, PanelEmpty } from "@/components/console/panel";
import { Button, buttonVariants } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { useDataFreshness } from "@/hooks/use-data-freshness";
import { hrefHistorico } from "@/lib/enlaces-licitaciones";
import { formatNumber } from "@/lib/utils";
import { SHORTCUTS } from "../detalle-columnas";
import { paramsComunes } from "../../_lib/en-plazo/estado";
import { escribirFiltros, pasa, puestos, SIN_FILTROS, sinPuesto } from "../../_lib/en-plazo/filtros";
import { cuantas as contar } from "../../_lib/en-plazo/orden";
import { trozos } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";

/** Debajo de la lista: hasta dónde llega, de cuándo es y dónde están las que ya cerraron. */
export function PieEnPlazo({ mesa, visibles, cuantas }: { mesa: Mesa; visibles: number; cuantas: number }) {
  const { relative } = useDataFreshness();
  return (
    <footer className="text-tf-meta text-muted-foreground border-divider bg-background flex flex-none flex-wrap items-center gap-x-4 gap-y-1 border-t px-4 py-2 md:px-6">
      <span className="tf-tnum">
        {/* Agrupada, una licitación con dos tecnologías sale en dos grupos: «del 1 al 58 de 42» no querría decir nada. */}
        {mesa.estado.grupo || visibles >= cuantas
          ? `${formatNumber(cuantas)} en la lista`
          : `Las ${formatNumber(visibles)} primeras de ${formatNumber(cuantas)}`}
      </span>
      {relative && <span>Actualizado {relative}</span>}
      <EnlaceIr href={hrefHistorico(paramsComunes(mesa.estado.filtros))}>Buscar también en las cerradas</EnlaceIr>
      <span className="ml-auto flex items-center gap-3 max-lg:hidden">
        {SHORTCUTS.map(({ key, label }) => (
          <span key={label} className="flex items-center gap-1">
            <Kbd>{key}</Kbd> {label}
          </span>
        ))}
      </span>
    </footer>
  );
}

/** Ninguna casa: se dice qué filtro quitar y cuántas saldrían, y se ofrece un aviso o mirar en las cerradas. */
export function VacioEnPlazo({ mesa }: { mesa: Mesa }) {
  const { estado, filtrar, rotulo, hoy, todas, filas } = mesa;
  const { filtros } = estado;
  const salidas = trozos(filtros, rotulo, hoy)
    .map((trozo) => {
      const resto = sinPuesto(filtros, trozo);
      // `filas` son las que casan con el texto: quitar el texto las recupera todas.
      const n = (trozo.de === "q" ? todas : filas).filter((fila) => pasa(fila, resto)).length;
      return { trozo, resto, n };
    })
    .filter(({ n }) => n > 0);
  const comunes = paramsComunes(filtros);
  // Un aviso admite un valor por criterio y no entiende lo excluido ni el Score: si algo se quedara fuera, avisaría de otra cosa.
  const escritos = Object.values(escribirFiltros(filtros)).filter(Boolean);
  const avisable =
    escritos.length === Object.keys(comunes).length && !Object.values(comunes).some((v) => v.includes(","));
  if (puestos(filtros).length === 0) {
    return (
      <PanelEmpty
        className="py-16"
        title="Hoy no hay ninguna licitación en plazo"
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
      hint={salidas.length > 0 ? "Quitando uno de los filtros sí hay." : undefined}
      action={
        <div className="flex flex-wrap justify-center gap-2">
          {salidas.map(({ trozo, resto, n }) => (
            <Button
              key={`${trozo.de}-${trozo.fuera ?? false}`}
              variant="outline"
              size="sm"
              onClick={() => filtrar(resto)}
            >
              Quitar «{`${trozo.union} ${trozo.texto}`.trim()}»<span className="text-primary">{contar(n)}</span>
            </Button>
          ))}
          <Button variant="outline" size="sm" onClick={() => filtrar(SIN_FILTROS)}>
            Quitar todos los filtros
          </Button>
          {avisable && (
            <Link
              href={`/mi-watchlist?prefill=${encodeURIComponent(JSON.stringify(comunes))}`}
              className={buttonVariants({ variant: "outline", size: "sm" })}
            >
              Avísame cuando salga una
            </Link>
          )}
          <Link href={hrefHistorico(comunes)} className={buttonVariants({ variant: "outline", size: "sm" })}>
            Buscar en las cerradas
          </Link>
        </div>
      }
    />
  );
}
