"use client";

/** Dos empresas frente a frente, en el sitio del resumen: se elige la segunda en el mapa o en la tabla. */

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import type { Competencia } from "../../_hooks/use-competencia";
import type { Empresa } from "../../_lib/preguntas";
import { duelo, ID_RESUMEN } from "../../_lib/resumen-empresa";

const TITULO = "font-display text-tf-title font-semibold text-balance outline-none";

export function ElegirRival({ nombre, onCancelar }: { nombre: string; onCancelar: () => void }) {
  return (
    <>
      <h3 id={ID_RESUMEN} tabIndex={-1} className={TITULO}>
        ¿Con quién comparas {nombre}?
      </h3>
      <p className="mt-2 mb-4">Pulsa otra empresa en el mapa o en las listas y las verás frente a frente.</p>
      <Button variant="outline" className="h-11 w-full md:h-10" onClick={onCancelar}>
        Cancelar
      </Button>
    </>
  );
}

export function Comparacion({ competencia, a, b }: { competencia: Competencia; a: Empresa; b: Empresa }) {
  const filas = duelo(a, b, competencia.data?.anterior ? competencia.tramo.antes : null);
  return (
    <>
      <h3 id={ID_RESUMEN} tabIndex={-1} className={TITULO}>
        {a.corto} y {b.corto}
      </h3>
      <table className="text-tf-body tf-tnum mt-3 w-full table-fixed">
        <thead>
          <tr className="text-tf-meta text-muted-foreground text-right align-bottom">
            <th scope="col" className="w-[38%] pb-1.5 text-left font-normal">
              {competencia.tramo.columnas[0]}
            </th>
            <th scope="col" className="pb-1.5 pl-2 font-medium">
              {a.corto}
            </th>
            <th scope="col" className="pb-1.5 pl-2 font-medium">
              {b.corto}
            </th>
          </tr>
        </thead>
        <tbody>
          {filas.map((fila) => (
            <tr key={fila.rotulo} className="border-divider border-t text-right">
              <th scope="row" className="text-muted-foreground py-2 text-left font-normal">
                {fila.rotulo}
              </th>
              <td className={cn("py-2 pl-2", fila.mas === "a" && "font-semibold")}>{fila.a}</td>
              <td className={cn("py-2 pl-2", fila.mas === "b" && "font-semibold")}>{fila.b}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-4 grid gap-2">
        <Button className="h-11" onClick={() => competencia.verRival()}>
          Ver el resumen de {b.corto}
        </Button>
        <Button variant="outline" className="h-11 md:h-10" onClick={competencia.dejarDeComparar}>
          Dejar de comparar
        </Button>
      </div>
    </>
  );
}
