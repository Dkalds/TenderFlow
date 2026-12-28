"use client";

/** Lo que sale del coste guardado: totales, equilibrio y margen por precio (CU-44). */

import { Aviso, StatCell, StatStrip } from "@/components/console/panel";
import { CABECERA_COLUMNA } from "@/components/ui/table";
import type { CosteOferta } from "@/hooks/use-pursuit-costes";
import type { Schemas } from "@/lib/api-types";
import { EMPTY, cn, formatCurrency, formatPercent } from "@/lib/utils";

type Margen = Schemas["MargenEscenario"];
type Presupuesto = Schemas["PresupuestoOferta"];

const PRECIO: Record<Margen["origen"], string> = {
  oferta_prevista: "Tu oferta prevista",
  defensivo: "Escenario defensivo",
  central: "Escenario central",
  competitivo: "Escenario competitivo",
  simulador: "Baja del simulador",
};

const pct = (fraccion: number | null | undefined) => (fraccion == null ? EMPTY : formatPercent(fraccion * 100));

/**
 * La baja de equilibrio a un decimal, siempre hacia abajo: 12,86 % leído como
 * 12,9 % sería una baja a la que ya se pierde dinero. Llega con cuatro
 * decimales; se pasa a entero antes de truncar para no arrastrar el error binario.
 */
const pctHaciaAbajo = (fraccion: number) => formatPercent(Math.floor(Math.round(fraccion * 10_000) / 10) / 10);

/** Por qué no hay margen para cada escenario. `null` cuando sí lo hay. */
export function motivoSinEscenarios({ base, ambito, importe_eur }: Presupuesto): string | null {
  const de = ambito === "lote" ? "del lote" : "del expediente";
  switch (base) {
    case "sin_iva":
      return null;
    case "con_iva":
      return `El presupuesto ${de} (${formatCurrency(importe_eur)}) lleva IVA y tu coste no: sin su base no se compara con las bajas.`;
    case "desconocido":
      return `La fuente no dice si el presupuesto ${de} (${formatCurrency(importe_eur)}) lleva IVA: sin saberlo no se compara con las bajas.`;
    case "sin_dato":
      return `No consta el presupuesto ${de}: sin él no se puede calcular el precio de cada baja.`;
  }
}

export function CosteResultado({ coste, desfasado }: { coste: CosteOferta; desfasado: boolean }) {
  const { resumen, presupuesto } = coste;
  if (!resumen) {
    // Sin líneas, el vacío lo pone el panel.
    if (!coste.lineas?.length) return null;
    return (
      <Aviso tone="warning" role="note" title="Falta el coste directo">
        Lo guardado son solo indirectos o líneas a cero. Con lo que cuesta ejecutar el contrato verás el margen de cada
        precio.
      </Aviso>
    );
  }
  const margenes = coste.margenes ?? [];
  const prevista = margenes.find((m) => m.origen === "oferta_prevista");
  const motivo = motivoSinEscenarios(presupuesto);
  const equilibrio = resumen.baja_equilibrio;

  return (
    <div className="space-y-3">
      {desfasado && (
        <p role="status" className="text-tf-meta text-warning">
          Tienes cambios sin guardar: estas cifras son del último coste guardado.
        </p>
      )}
      <div className="space-y-3">
        <StatStrip columns={4}>
          <StatCell label="Coste directo" value={formatCurrency(resumen.directo_eur)} />
          <StatCell label="Indirectos" value={formatCurrency(resumen.indirectos_eur)} />
          <StatCell
            label="Coste total y precio de equilibrio"
            value={formatCurrency(resumen.total_eur)}
            hint={
              equilibrio == null
                ? undefined
                : equilibrio < 0
                  ? "Por encima del presupuesto"
                  : `Baja máxima sin perder: ${pctHaciaAbajo(equilibrio)}`
            }
          />
          <StatCell
            label="Margen de tu oferta prevista"
            value={prevista ? formatCurrency(prevista.margen_eur) : EMPTY}
            tono={prevista ? (prevista.margen_eur < 0 ? "destructive" : "success") : undefined}
            hint={
              prevista
                ? `${pct(prevista.margen_pct)} de ${formatCurrency(prevista.precio_eur)} sin IVA`
                : "Todavía sin oferta prevista"
            }
          />
        </StatStrip>

        {margenes.length > 0 && (
          <div className="overflow-x-auto">
            <table className="text-tf-body w-full">
              <caption className="sr-only">Margen a cada precio, sin IVA</caption>
              <thead>
                <tr className="border-divider border-b">
                  <th scope="col" className={cn(CABECERA_COLUMNA, "py-1.5 pr-3 text-left")}>
                    Precio
                  </th>
                  <th scope="col" className={cn(CABECERA_COLUMNA, "px-3 py-1.5 text-right max-md:hidden")}>
                    Baja
                  </th>
                  <th scope="col" className={cn(CABECERA_COLUMNA, "px-1.5 py-1.5 text-right md:px-3")}>
                    Importe sin IVA
                  </th>
                  <th scope="col" className={cn(CABECERA_COLUMNA, "px-1.5 py-1.5 text-right md:px-3")}>
                    Margen
                  </th>
                  <th scope="col" className={cn(CABECERA_COLUMNA, "py-1.5 pl-1.5 text-right md:pl-3")}>
                    <span className="sr-only">Margen en </span>%
                  </th>
                </tr>
              </thead>
              <tbody>
                {margenes.map((m) => {
                  const pierde = m.margen_eur < 0;
                  return (
                    <tr
                      key={`${m.origen}-${m.baja}`}
                      className={cn(
                        "border-divider-subtle border-b last:border-b-0",
                        m.origen === "oferta_prevista" && "bg-muted/40 font-medium",
                      )}
                    >
                      <th
                        scope="row"
                        className={cn(
                          "py-1.5 pr-1.5 text-left md:pr-3",
                          m.origen === "oferta_prevista" ? "font-medium" : "font-normal",
                        )}
                      >
                        {PRECIO[m.origen]}
                        {m.baja != null && (
                          <span className="text-tf-meta text-muted-foreground block font-normal md:hidden">
                            {pct(m.baja)} de baja
                          </span>
                        )}
                      </th>
                      <td className="tf-tnum px-3 py-1.5 text-right max-md:hidden">{pct(m.baja)}</td>
                      <td className="tf-tnum px-1.5 py-1.5 text-right md:px-3">{formatCurrency(m.precio_eur)}</td>
                      <td className={cn("tf-tnum px-1.5 py-1.5 text-right md:px-3", pierde && "text-destructive")}>
                        {formatCurrency(m.margen_eur)}
                      </td>
                      <td className={cn("tf-tnum py-1.5 pl-1.5 text-right md:pl-3", pierde && "text-destructive")}>
                        {pct(m.margen_pct)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {motivo ? (
        <Aviso tone="warning" role="note">
          {motivo}
        </Aviso>
      ) : (
        <p className="text-tf-meta text-muted-foreground">
          Las bajas van sobre el presupuesto {presupuesto.ambito === "lote" ? "del lote" : "del expediente"}:{" "}
          {formatCurrency(presupuesto.importe_eur)} sin IVA.
        </p>
      )}
    </div>
  );
}
