"use client";

import { useState } from "react";
import dynamic from "next/dynamic";
import { Download, SlidersHorizontal } from "lucide-react";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { puestos } from "../../_lib/en-plazo/filtros";
import { escribirOrden, leerOrden, type ColumnaTabla } from "../../_lib/en-plazo/orden";
import type { Mesa } from "../../_hooks/use-mesa";

const FiltrosMovil = dynamic(() => import("./filtros-movil").then((modulo) => modulo.FiltrosMovil), { ssr: false });

/** Las órdenes que se piden con el dedo; las demás, desde la tabla del ordenador. */
const ORDENES: readonly (readonly [string, string])[] = [
  ["score.desc", "Mejor Score"],
  ["cierre", "Antes cierran"],
  ["importe.desc", "Más importe"],
  ["publicacion.desc", "Más recientes"],
];
const COLUMNAS_ORDEN: readonly ColumnaTabla[] = ["score", "cierre", "importe", "publicacion"];

/** Lo que en el ordenador hace la cabecera de la tabla: filtrar, ordenar y exportar. Se queda arriba al bajar. */
export function BarraMovil({ mesa, cuantas, onExportar }: { mesa: Mesa; cuantas: number; onExportar: () => void }) {
  const [abierta, setAbierta] = useState(false);
  const { estado, cambiar } = mesa;
  const n = puestos(estado.filtros).length;
  const actual = escribirOrden(estado.orden);
  return (
    <div className={cn(MARCO, "sticky top-0 z-10 flex flex-none items-center gap-2 px-4 pb-2.5 md:hidden")}>
      <Button
        variant="ghost"
        className="bg-rail-hover h-11"
        aria-haspopup="dialog"
        disabled={mesa.cargando}
        onClick={() => setAbierta(true)}
      >
        <SlidersHorizontal aria-hidden="true" />
        Filtros{n > 0 && ` (${n})`}
      </Button>
      <label className="min-w-0 flex-1">
        <span className="sr-only">Ordenar por</span>
        <select
          value={actual}
          onChange={(event) => cambiar({ orden: leerOrden(event.target.value, COLUMNAS_ORDEN) })}
          className="text-campo bg-rail-hover h-11 w-full rounded-md px-2.5"
        >
          {ORDENES.map(([valor, nombre]) => (
            <option key={valor} value={valor}>
              {nombre}
            </option>
          ))}
          {!ORDENES.some(([valor]) => valor === actual) && <option value={actual}>Orden de la vista</option>}
        </select>
      </label>
      <Button
        variant="ghost"
        size="icon"
        className="h-11 w-11"
        aria-label="Exportar la lista"
        disabled={!cuantas || mesa.buscando || mesa.volverABuscar != null}
        onClick={onExportar}
      >
        <Download aria-hidden="true" />
      </Button>
      {abierta && <FiltrosMovil mesa={mesa} cuantas={cuantas} onCerrar={() => setAbierta(false)} />}
    </div>
  );
}
