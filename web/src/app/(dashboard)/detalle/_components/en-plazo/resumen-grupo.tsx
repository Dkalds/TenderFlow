"use client";

import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { cuantas, type Grupo } from "../../_lib/en-plazo/orden";
import { rotuloDia } from "../../_lib/en-plazo/titular";
import type { ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";

/** El encabezado de un grupo: qué hay dentro sin abrirlo. Se pulsa para plegarlo. */
export function ResumenGrupo({
  grupo,
  plegado,
  hoy,
  onPlegar,
}: {
  grupo: Grupo;
  plegado: boolean;
  hoy: number;
  onPlegar: () => void;
}) {
  const datos = [
    grupo.mediana != null && `la mitad pasa de ${formatCompactCurrency(grupo.mediana)}`,
    grupo.primerCierre != null && `primer cierre ${rotuloDia(grupo.primerCierre, hoy)}`,
    grupo.calientes > 0 && cuantas(grupo.calientes, "caliente", "calientes"),
  ].filter(Boolean);
  return (
    <button
      type="button"
      aria-expanded={!plegado}
      onClick={onPlegar}
      className="text-tf-body flex min-h-11 w-full items-center gap-3 px-4 py-1.5 text-left md:px-6"
    >
      <ChevronDown
        aria-hidden="true"
        className={cn("text-muted-foreground h-4 w-4 flex-none transition-transform", plegado && "-rotate-90")}
      />
      <span className="flex min-w-0 flex-wrap items-baseline gap-x-3">
        <span className="font-semibold">{grupo.titulo}</span>
        <span className="tf-tnum text-tf-meta text-muted-foreground font-normal">
          {[cuantas(grupo.filas.length), ...datos].join(" · ")}
        </span>
      </span>
    </button>
  );
}

/** «Ver 50 más» de la lista o «Ver las 34» de un grupo. */
export function VerMas({
  tramo: { grupo, plegado, quedan, filas },
  paso,
  onVerMas,
}: {
  tramo: ListaEnPlazo["tramos"][number];
  paso: number;
  onVerMas: ListaEnPlazo["verMas"];
}) {
  if (plegado || quedan === 0) return null;
  return (
    <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => onVerMas(grupo?.clave)}>
      {grupo ? `Ver las ${quedan + filas.length}` : `Ver ${Math.min(paso, quedan)} más`}
    </Button>
  );
}
