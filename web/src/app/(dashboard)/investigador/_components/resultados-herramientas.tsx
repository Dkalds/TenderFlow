"use client";

/** Qué se hace con unos resultados: ordenarlos, convertir la búsqueda en una alerta o exportarlos. */

import { useId } from "react";
import Link from "next/link";
import { Bell, Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { toast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { ORDENES, type Orden, type SearchResult } from "../_lib/types";
import { CLASE_SELECT } from "./lista-contratos";

/** El CSV se compone al pedirlo: su código no viaja con la primera carga. */
async function exportar(results: SearchResult[], source: string | null) {
  try {
    const { exportCSV } = await import("../_lib/export-csv");
    exportCSV(results, source);
  } catch {
    toast.error("No se pudo exportar. Vuelve a intentarlo.");
  }
}

/** La regla se termina en Mi Watchlist, que enseña cuánto avisaría: aquí no se crea nada a ciegas. */
export function CrearAlerta({ href }: { href: string }) {
  return (
    <Button asChild variant="outline" className="px-3 max-md:h-11 max-md:flex-1">
      <Link href={href}>
        <Bell aria-hidden="true" />
        Crear alerta
      </Link>
    </Button>
  );
}

export function HerramientasResultados({
  results,
  source,
  orden,
  onOrdenar,
  hrefAlerta,
}: {
  results: SearchResult[];
  source: string | null;
  orden: Orden;
  onOrdenar: (orden: Orden) => void;
  hrefAlerta: string;
}) {
  const idOrden = useId();
  // Sin palabras no hay relevancia: la API ya devuelve lo más reciente.
  const soloFiltros = source === "filtros";
  const ordenes = soloFiltros ? ORDENES.filter((o) => o.value !== "relevancia") : ORDENES;
  // El último recurso no se ordena: la API lo da siempre por fecha.
  const seOrdena = results.length > 1 && source !== "like";
  return (
    <div className="flex flex-wrap items-center gap-2 max-md:w-full">
      {seOrdena && (
        <span className="flex items-center gap-2 max-md:basis-full">
          <label htmlFor={idOrden} className="text-tf-meta text-muted-foreground">
            Ordenar por
          </label>
          <select
            id={idOrden}
            value={soloFiltros && orden === "relevancia" ? "recientes" : orden}
            onChange={(e) => onOrdenar(e.target.value as Orden)}
            className={cn(CLASE_SELECT, "max-md:flex-1")}
          >
            {ordenes.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </span>
      )}
      <CrearAlerta href={hrefAlerta} />
      {results.length > 0 && (
        <Button
          variant="outline"
          className="px-3 max-md:h-11 max-md:flex-1"
          onClick={() => void exportar(results, source)}
        >
          <Download aria-hidden="true" />
          Exportar CSV
        </Button>
      )}
    </div>
  );
}
