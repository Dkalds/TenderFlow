"use client";

/** El mercado frente al mismo tramo de antes, y sus contratos mes a mes. */

import { GlosarioHint } from "@/components/ui/glosario-hint";
import { medidas } from "@/lib/medidas";
import { cn, formatMonth, formatNumber } from "@/lib/utils";

import type { CompetitorsData } from "../../_hooks/competidores-types";
import { filasMercado, frasePymes, tituloMercado } from "../../_lib/mercado";
import type { Tramo } from "../../_lib/tramo";
import { CABECERA, CELDA, PAPEL, Seccion } from "./piezas";

export function Mercado({ data, tramo }: { data: CompetitorsData; tramo: Tramo }) {
  const meses = data.meses ?? [];
  return (
    <Seccion titulo={tituloMercado(data, tramo.antes)}>
      <div className={cn("grid gap-5", meses.length > 1 && "xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]")}>
        <Medidas data={data} tramo={tramo} />
        {meses.length > 1 ? <Meses data={data} /> : null}
      </div>
    </Seccion>
  );
}

function Medidas({ data, tramo }: { data: CompetitorsData; tramo: Tramo }) {
  const comparado = data.anterior != null && tramo.antes != null;
  return (
    <div className={cn(PAPEL, "px-2 pt-1.5 pb-1")}>
      <table className="tf-tnum w-full">
        <thead>
          <tr className="border-border border-b">
            <th scope="col" className={cn(CABECERA, "text-left")}>
              Medida
            </th>
            <th scope="col" className={cn(CABECERA, "text-right")}>
              {tramo.columnas[0]}
            </th>
            {comparado ? (
              <>
                <th scope="col" className={cn(CABECERA, "text-right max-md:hidden")}>
                  {tramo.columnas[1]}
                </th>
                <th scope="col" className={cn(CABECERA, "text-right max-md:hidden")}>
                  Cambio
                </th>
              </>
            ) : null}
          </tr>
        </thead>
        <tbody>
          {filasMercado(data).map((fila) => (
            <tr key={fila.rotulo} className="border-divider border-b last:border-0">
              <th scope="row" className={cn(CELDA, "text-muted-foreground text-left font-normal")}>
                <span className="inline-flex items-center gap-1.5">
                  {fila.rotulo}
                  {fila.termino ? <GlosarioHint termino={fila.termino} /> : null}
                </span>
              </th>
              <td className={cn(CELDA, "text-right font-semibold")}>
                {fila.ahora}
                {comparado && fila.antes ? (
                  <span className="text-tf-meta text-muted-foreground block font-normal md:hidden">
                    {fila.antes} {tramo.antes}, {fila.cambio}
                  </span>
                ) : null}
              </td>
              {comparado ? (
                <>
                  <td className={cn(CELDA, "text-muted-foreground text-right max-md:hidden")}>
                    {fila.antes ?? "sin dato"}
                  </td>
                  <td className={cn(CELDA, "text-right max-md:hidden")}>{fila.cambio}</td>
                </>
              ) : null}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Meses({ data }: { data: CompetitorsData }) {
  const meses = data.meses ?? [];
  const mayor = Math.max(1, ...meses.map((m) => m.count));
  const pymes = frasePymes(data);
  return (
    <div className={cn(PAPEL, "flex flex-col px-5 pt-4 pb-3.5")}>
      <h3 className="font-semibold">Contratos ganados mes a mes</h3>
      <div
        role="img"
        aria-label={`Contratos por mes: ${meses.map((m) => `${formatMonth(m.mes, true)}, ${m.count}`).join("; ")}`}
        className="text-tf-meta text-muted-foreground tf-tnum mt-auto flex items-end gap-1 pt-4 md:gap-1.5"
      >
        {meses.map(({ mes, count }) => (
          <span key={mes} className="flex min-w-0 flex-1 flex-col items-center">
            <span className={cn("text-foreground", count === mayor && "font-semibold")}>{formatNumber(count)}</span>
            {/* El alto útil va en la caja: la barra es una parte de ella. */}
            <span className="flex h-24 w-full max-w-7 items-end">
              <span
                ref={medidas({ height: `${Math.max((count / mayor) * 100, 1.5)}%` })}
                className={cn("w-full rounded-t-sm", count === mayor ? "bg-primary" : "bg-primary-ramp-2")}
              />
            </span>
            <span className="mt-1">{formatMonth(mes)}</span>
          </span>
        ))}
      </div>
      {pymes ? (
        <p className="border-divider text-tf-body text-muted-foreground mt-3.5 border-t pt-2.5">{pymes}</p>
      ) : null}
    </div>
  );
}
