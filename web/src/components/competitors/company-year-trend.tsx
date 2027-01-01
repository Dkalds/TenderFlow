"use client";

/** Lo que gana la empresa cada año, con todos sus años aunque el periodo elegido sea más corto. */

import { Pista } from "@/components/ui/pista";
import { medidas } from "@/lib/medidas";
import { cn, diaISO, formatCurrency, formatNumber } from "@/lib/utils";

import { PAPEL, Seccion } from "@/app/(dashboard)/competencia/_components/competidores/piezas";
import { añosSeguidos, escalaAnual, tituloAnual } from "@/app/(dashboard)/competencia/_lib/analisis";

import type { CompanyYear } from "./company-profile-types";

/** Con muchos años el dibujo se desplaza, y lo último es lo que se busca. Fuera del componente: una vez, al montar. */
const alFinal = (nodo: HTMLElement | null) => {
  if (nodo) nodo.scrollLeft = nodo.scrollWidth;
};

const contratosDe = ({ contratos }: CompanyYear) =>
  contratos === 1 ? "1 contrato" : `${formatNumber(contratos)} contratos`;

export function CompanyYearTrend({ rows }: { rows: readonly CompanyYear[] }) {
  const años = añosSeguidos(rows);
  const { unidad, cifra } = escalaAnual(años);
  const mayor = Math.max(...años.map((a) => a.importe), 1);
  const esteAño = Number(diaISO().slice(0, 4));

  return (
    <Seccion titulo={tituloAnual(años)}>
      <div className={cn(PAPEL, "px-4 pt-4 pb-3.5")}>
        {años.length ? (
          <>
            <div ref={alFinal} className="overflow-x-auto">
              <ol aria-hidden="true" className="tf-tnum flex gap-1.5 md:gap-3">
                {años.map((año) => {
                  const enCurso = año.anio === esteAño;
                  return (
                    <Pista
                      key={año.anio}
                      contenido={`${año.anio}: ${formatCurrency(año.importe)}, ${contratosDe(año)}${enCurso ? ", hasta hoy" : ""}`}
                    >
                      <li className="max-w-40 min-w-11 flex-1 text-center">
                        <div className="flex h-52 flex-col justify-end">
                          <span className="font-medium">{cifra(año.importe)}</span>
                          {/* Sin transición de altura: es una medida, no algo que se mueva. */}
                          <div
                            ref={medidas({ height: `${(año.importe / mayor) * 86}%` })}
                            className={cn(
                              "border-foreground/25 mt-1 min-h-0.5 rounded-t-sm border-b",
                              año.anio === esteAño - 1
                                ? "bg-primary"
                                : enCurso
                                  ? "bg-primary-soft ring-primary-line-strong ring-1 ring-inset"
                                  : "bg-primary-ramp-2",
                            )}
                          />
                        </div>
                        <p className={cn("mt-1.5", año.anio === esteAño - 1 && "font-semibold")}>{año.anio}</p>
                        <p className="text-tf-meta text-muted-foreground">{formatNumber(año.contratos)}</p>
                      </li>
                    </Pista>
                  );
                })}
              </ol>
            </div>
            <div className="text-tf-meta text-muted-foreground mt-3 flex flex-wrap items-center justify-between gap-x-5 gap-y-1">
              <p>{unidad} y, debajo del año, número de contratos.</p>
              <p className="inline-flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className="bg-primary-soft ring-primary-line-strong size-3 flex-none rounded-sm ring-1 ring-inset"
                />
                <span>Año en curso · dato parcial</span>
              </p>
            </div>
            {/* `sr-only` en un envoltorio y no en la tabla: una tabla no encoge por
                debajo de su contenido y ensancharía la caja con scroll que la contuviera. */}
            <div className="sr-only">
              <table>
                <caption>Lo que ha ganado cada año</caption>
                <thead>
                  <tr>
                    <th scope="col">Año</th>
                    <th scope="col">Contratos</th>
                    <th scope="col">Importe</th>
                  </tr>
                </thead>
                <tbody>
                  {años.map((año) => (
                    <tr key={año.anio}>
                      <th scope="row">{año.anio}</th>
                      <td>{formatNumber(año.contratos)}</td>
                      <td>{formatCurrency(año.importe)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="text-tf-body text-muted-foreground py-6 text-center">Ninguno de sus contratos dice su fecha.</p>
        )}
      </div>
    </Seccion>
  );
}
