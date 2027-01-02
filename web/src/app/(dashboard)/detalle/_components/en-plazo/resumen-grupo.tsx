"use client";

import { flushSync } from "react-dom";
import { ChevronDown } from "lucide-react";
import { useAnnounce } from "@/components/live-region";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { consultaDe } from "../../_lib/en-plazo/estado";
import { cuantas } from "../../_lib/en-plazo/orden";
import { rotuloDia } from "../../_lib/en-plazo/titular";
import { PAGINA, type ListaEnPlazo } from "../../_hooks/use-lista-en-plazo";
import type { Mesa } from "../../_hooks/use-mesa";

/**
 * El encabezado de un grupo: qué hay dentro sin abrirlo. Se pulsa para plegarlo, y desde
 * él se marca entero o se deja solo en la lista.
 */
export function ResumenGrupo({
  mesa: { hoy, estado, filtrar },
  lista,
  tramo: { grupo, plegado },
  marcadas,
  onMarcarVarias,
  como: Nombre = "div",
}: {
  /** En la tabla el encabezado es la celda; en las tarjetas, un `h2`. */
  como?: "div" | "h2";
  mesa: Mesa;
  lista: ListaEnPlazo;
  tramo: ListaEnPlazo["tramos"][number];
  marcadas: ReadonlySet<string>;
  onMarcarVarias: (ids: readonly string[]) => void;
}) {
  if (!grupo) return null;
  const datos = [
    grupo.mediana != null && `la mitad pasa de ${formatCompactCurrency(grupo.mediana)}`,
    grupo.primerCierre != null && `primer cierre ${rotuloDia(grupo.primerCierre, hoy)}`,
    grupo.calientes > 0 && cuantas(grupo.calientes, "caliente", "calientes"),
  ].filter(Boolean);
  const ids = grupo.filas.map((fila) => fila.id);
  const suyas = grupo.solo?.(estado.filtros);
  // Con los filtros que ya dejan solo ese grupo (y las que además son de otro), el botón no haría nada.
  const acota = suyas && consultaDe({ ...estado, filtros: suyas }) !== consultaDe(estado);
  return (
    <div className="flex min-h-11 items-center gap-2 pr-4 pl-4 md:pl-6">
      <Checkbox
        className="diana-tactil relative block h-3.5 w-3.5 flex-none max-md:h-4 max-md:w-4 pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']"
        aria-label={`Seleccionar el grupo ${grupo.titulo}`}
        checked={ids.every((id) => marcadas.has(id))}
        onCheckedChange={() => onMarcarVarias(ids)}
      />
      <Nombre className="min-w-0">
        <button
          type="button"
          data-grupo=""
          aria-expanded={!plegado}
          onClick={() => lista.plegar(grupo.clave, !plegado)}
          className="text-tf-body flex min-h-11 min-w-0 items-center gap-2 px-1.5 py-1.5 text-left"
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
      </Nombre>
      {acota && lista.tramos.length > 1 && (
        <Button
          variant="link"
          size="xs"
          className="flex-none font-medium max-md:ml-auto max-md:h-11"
          aria-label={`Ver solo ${grupo.titulo}`}
          onClick={() => filtrar(suyas)}
        >
          Ver solo
        </Button>
      )}
    </div>
  );
}

/** «Ver 50 más» de la lista o de un grupo, o «Ver las 34» si con eso se ve entero. */
export function VerMas({
  tramo: { grupo, plegado, quedan, filas },
  onVerMas,
}: {
  tramo: ListaEnPlazo["tramos"][number];
  onVerMas: ListaEnPlazo["verMas"];
}) {
  const announce = useAnnounce();
  if (plegado || quedan === 0) return null;
  return (
    <Button
      variant="outline"
      size="sm"
      className="max-md:h-11"
      onClick={(event) => {
        const lista = event.currentTarget.closest("tbody, section");
        // Ya pintadas, el foco va a la primera nueva: el botón baja con ellas o desaparece.
        flushSync(() => onVerMas(grupo?.clave));
        lista?.querySelectorAll<HTMLElement>("tr[tabindex], li :is(h2, h3) a")[filas.length]?.focus();
        announce(`${cuantas(Math.min(PAGINA, quedan))} más en la lista`);
      }}
    >
      {grupo && quedan <= PAGINA ? `Ver las ${quedan + filas.length}` : `Ver ${Math.min(PAGINA, quedan)} más`}
    </Button>
  );
}

/** Por empresa puede haber miles de grupos: también se enseñan por páginas. */
export function VerMasGrupos({ lista: { masGrupos, verMas, tramos } }: { lista: ListaEnPlazo }) {
  const announce = useAnnounce();
  if (masGrupos === 0) return null;
  return (
    <div className="sticky left-0 p-4 text-center">
      <Button
        variant="outline"
        size="sm"
        className="max-md:h-11"
        onClick={() => {
          flushSync(() => verMas());
          document.querySelectorAll<HTMLElement>("[data-grupo]")[tramos.length]?.focus();
          announce(`${cuantas(Math.min(PAGINA, masGrupos), "grupo", "grupos")} más en la lista`);
        }}
      >
        {masGrupos === 1 ? "Ver un grupo más" : `Ver ${Math.min(PAGINA, masGrupos)} grupos más`}
      </Button>
    </div>
  );
}
