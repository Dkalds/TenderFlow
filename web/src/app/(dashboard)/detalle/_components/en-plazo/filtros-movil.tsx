"use client";

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useEtiquetas } from "@/hooks/use-etiquetas";
import { cn } from "@/lib/utils";
import { puestos, SIN_FILTROS, type Columna } from "../../_lib/en-plazo/filtros";
import { cuantas as contar, GRUPOS } from "../../_lib/en-plazo/orden";
import { NOMBRE_COLUMNA } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { FiltroDeColumna } from "./menu-columna";
import { ListaEtiquetas } from "./menus";
import { useTrozos } from "./titular";

/** Primero lo que más se toca. */
const COLUMNAS: readonly Columna[] = [
  "tecnologia",
  "importe",
  "cierre",
  "ccaa",
  "score",
  "tipo",
  "organo",
  "procedimiento",
  "provincia",
  "estado",
  "publicacion",
];

/** Un filtro de la hoja: su nombre, lo que tiene puesto y, desplegado, con qué se cambia. */
function Seccion({
  nombre,
  puesto,
  abierta,
  onAlternar,
  children,
}: {
  nombre: string;
  puesto: string;
  abierta: boolean;
  onAlternar: () => void;
  children: React.ReactNode;
}) {
  return (
    <section className="border-divider border-t">
      <h3>
        <button
          type="button"
          aria-expanded={abierta}
          onClick={(event) => {
            const seccion = event.currentTarget.closest("section");
            onAlternar();
            // Al plegarse la anterior, la que se abre se iría por arriba; la última abre por debajo del borde.
            if (!abierta) requestAnimationFrame(() => seccion?.scrollIntoView({ block: "start" }));
          }}
          className="text-tf-body flex min-h-12 w-full items-center gap-3 text-left font-medium"
        >
          {nombre}
          <span className="text-primary min-w-0 flex-1 truncate text-right font-normal">{puesto}</span>
          <ChevronDown
            aria-hidden="true"
            className={cn("text-muted-foreground h-4 w-4 transition-transform", abierta && "rotate-180")}
          />
        </button>
      </h3>
      {abierta && <div className="pb-4">{children}</div>}
    </section>
  );
}

/** Todos los filtros en una hoja: cada columna se despliega con su reparto o su lista de valores. */
export function FiltrosMovil({ mesa, cuantas, onCerrar }: { mesa: Mesa; cuantas: number; onCerrar: () => void }) {
  const { estado, filtrar, cambiar } = mesa;
  const [desplegada, setDesplegada] = useState<Columna | "etiqueta" | null>("tecnologia");
  const trozos = useTrozos(mesa);
  const hayEtiquetas = (useEtiquetas().data ?? []).length > 0;
  const seccion = (de: Columna | "etiqueta") => ({
    puesto: trozos
      .filter((trozo) => trozo.de === de)
      .map((trozo) => trozo.texto)
      .join(", "),
    abierta: desplegada === de,
    onAlternar: () => setDesplegada(desplegada === de ? null : de),
  });
  return (
    <Sheet open onOpenChange={(abierta) => !abierta && onCerrar()}>
      <SheetContent
        side="bottom"
        aria-describedby={undefined}
        className="flex max-h-[88dvh] flex-col gap-0 rounded-t-xl p-0"
      >
        <SheetTitle className="flex-none px-4 pt-4 pb-3">Filtros</SheetTitle>
        <div className="min-h-0 flex-1 overflow-y-auto px-4">
          <label className="text-tf-body border-divider flex items-center justify-between gap-3 border-t py-2">
            Agrupar por
            <select
              value={estado.grupo ?? ""}
              onChange={(event) => cambiar({ grupo: GRUPOS.find((g) => g === event.target.value) ?? null })}
              className="text-campo border-input bg-card h-11 rounded-md border px-2.5"
            >
              <option value="">Sin agrupar</option>
              {GRUPOS.map((grupo) => (
                <option key={grupo} value={grupo}>
                  {grupo === "cierre" ? "Semana de cierre" : NOMBRE_COLUMNA[grupo]}
                </option>
              ))}
            </select>
          </label>
          {COLUMNAS.map((columna) => (
            <Seccion key={columna} nombre={NOMBRE_COLUMNA[columna]} {...seccion(columna)}>
              <FiltroDeColumna mesa={mesa} columna={columna} />
            </Seccion>
          ))}
          {hayEtiquetas && (
            <Seccion nombre="Etiqueta" {...seccion("etiqueta")}>
              <ListaEtiquetas mesa={mesa} />
            </Seccion>
          )}
        </div>
        <div className="border-divider flex flex-none gap-2 border-t px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
          <Button
            variant="outline"
            className="h-11"
            disabled={puestos(estado.filtros).length === 0}
            onClick={() => filtrar(SIN_FILTROS)}
          >
            Quitar todos
          </Button>
          <Button className="h-11 flex-1" onClick={onCerrar}>
            Ver {mesa.volverABuscar || mesa.buscando ? "licitaciones" : contar(cuantas)}
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
