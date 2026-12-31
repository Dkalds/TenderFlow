"use client";

/** Al pie del abanico: qué es cada marca y lo que queda fuera de los días. */

import { List } from "lucide-react";
import { EnlaceIr } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { formatNumber } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { marcaDe, NOMBRE_MARCA, type Marca } from "./abanico-texto";
import { DibujoMarca } from "./marca";

const MARCAS = Object.keys(NOMBRE_MARCA) as Marca[];

export function Pie({ agenda }: { agenda: Agenda }) {
  const { compromisos, contratosLejanos, conteos } = agenda;
  const presentes = new Set(compromisos.map(marcaDe));

  return (
    <div data-slot="abanico-pie" className="flex flex-none flex-wrap items-center gap-x-5 gap-y-2 pt-1.5">
      {presentes.size > 0 && (
        <ul
          aria-label="Qué es cada marca"
          className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-x-4 gap-y-1"
        >
          {MARCAS.filter((marca) => presentes.has(marca)).map((marca) => (
            <li key={marca} className="flex items-center gap-1.5">
              <span className="text-foreground">
                <DibujoMarca marca={marca} />
              </span>
              {NOMBRE_MARCA[marca]}
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 md:ml-auto">
        {contratosLejanos > 0 && (
          <span className="text-tf-meta text-muted-foreground">
            {contratosLejanos === 1
              ? "1 contrato tuyo aún no pide nada."
              : `${formatNumber(contratosLejanos)} contratos tuyos aún no piden nada.`}
          </span>
        )}
        <EnlaceIr href="/oportunidades?vista=cartera">Todos tus contratos</EnlaceIr>
        {agenda.sinReglas && <EnlaceIr href="/mi-watchlist">Crea tu primera regla</EnlaceIr>}
        {conteos.triaje > 0 && (
          <Button type="button" variant="outline" size="sm" onClick={() => agenda.setCarril("triaje")}>
            Por triar <span className="tf-tnum font-semibold">{formatNumber(conteos.triaje)}</span>
          </Button>
        )}
        <Button
          type="button"
          variant={agenda.soloMios ? "tinted" : "outline"}
          size="sm"
          aria-pressed={agenda.soloMios}
          onClick={agenda.alternarSoloMios}
        >
          Solo míos
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={() => agenda.verLista(true)}>
          <List aria-hidden="true" />
          Ver en lista
        </Button>
      </div>
    </div>
  );
}
