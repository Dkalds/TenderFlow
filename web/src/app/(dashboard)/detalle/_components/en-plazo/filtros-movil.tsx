"use client";

import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";
import { filtrada, SIN_FILTROS, type Columna } from "../../_lib/en-plazo/filtros";
import { cuantas as contar, GRUPOS } from "../../_lib/en-plazo/orden";
import { NOMBRE_COLUMNA, trozos } from "../../_lib/en-plazo/titular";
import type { Mesa } from "../../_hooks/use-mesa";
import { FiltroDeColumna } from "./menu-columna";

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

/** Todos los filtros en una hoja: cada columna se despliega con su reparto o su lista de valores. */
export function FiltrosMovil({ mesa, cuantas, onCerrar }: { mesa: Mesa; cuantas: number; onCerrar: () => void }) {
  const { estado, filtrar, cambiar, rotulo, hoy } = mesa;
  const [desplegada, setDesplegada] = useState<Columna | null>("tecnologia");
  const puestos = trozos(estado.filtros, rotulo, hoy);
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
          {COLUMNAS.map((columna) => {
            const abierta = desplegada === columna;
            const valor = puestos.filter((trozo) => trozo.de === columna).map((trozo) => trozo.texto);
            return (
              <section key={columna} className="border-divider border-t">
                <h3>
                  <button
                    type="button"
                    aria-expanded={abierta}
                    onClick={() => setDesplegada(abierta ? null : columna)}
                    className="text-tf-body flex min-h-12 w-full items-center gap-3 text-left font-medium"
                  >
                    {NOMBRE_COLUMNA[columna]}
                    <span
                      className={cn(
                        "min-w-0 flex-1 truncate text-right font-normal",
                        filtrada(estado.filtros, columna) ? "text-primary" : "text-muted-foreground",
                      )}
                    >
                      {valor.join(", ")}
                    </span>
                    <ChevronDown
                      aria-hidden="true"
                      className={cn("text-muted-foreground h-4 w-4 transition-transform", abierta && "rotate-180")}
                    />
                  </button>
                </h3>
                {abierta && (
                  <div className="pb-4">
                    <FiltroDeColumna mesa={mesa} columna={columna} />
                  </div>
                )}
              </section>
            );
          })}
        </div>
        <div className="border-divider flex flex-none gap-2 border-t px-4 pt-3 pb-[calc(0.75rem+env(safe-area-inset-bottom))]">
          <Button
            variant="outline"
            className="h-11"
            disabled={puestos.length === 0}
            onClick={() => filtrar(SIN_FILTROS)}
          >
            Quitar todos
          </Button>
          <Button className="h-11 flex-1" onClick={onCerrar}>
            Ver {contar(cuantas)}
          </Button>
        </div>
      </SheetContent>
    </Sheet>
  );
}
