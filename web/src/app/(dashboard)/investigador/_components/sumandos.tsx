"use client";

/** Los contratos de una suma, de mayor a menor, con su burbuja. Cada uno se puede apartar. */

import { useState } from "react";
import { Segmented, SUPERFICIE_PANEL } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Button } from "@/components/ui/button";
import { cn, formatCompactCurrency, formatNumber } from "@/lib/utils";
import { contratos } from "../_lib/frases";
import type { Vaso } from "./dibujo-vasos";
import { MostrarMas } from "./lista-contratos";

const DE_ENTRADA = 6;
const MAS = 12;

export function Sumandos({
  vaso: { nombre, puntos, total },
  importeDe,
  apartados,
  onAlternar,
  anios,
  onAnio,
}: {
  vaso: Vaso;
  importeDe: string;
  apartados: ReadonlySet<string>;
  onAlternar: (id: string) => void;
  anios: readonly string[];
  onAnio: (anio: string) => void;
}) {
  const [vistos, setVistos] = useState(DE_ENTRADA);
  const mayor = Math.max(1, puntos[0]?.importe ?? 0);
  const de = nombre ? ` de ${nombre}` : "";
  return (
    <section aria-labelledby="investigador-sumandos" className={cn(SUPERFICIE_PANEL, "@container overflow-clip p-0")}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <h3 id="investigador-sumandos" className="font-display text-tf-title flex-1">
          {puntos.length < total
            ? `Los ${formatNumber(puntos.length)} mayores de ${contratos(total)}${de}`
            : total === 1
              ? `El contrato${de}`
              : `Los ${contratos(total)}${de}`}
        </h3>
        {anios.length > 0 && nombre && (
          <Segmented
            aria-label="Año"
            value={nombre}
            onChange={onAnio}
            options={anios.map((anio) => ({ value: anio, label: anio }))}
          />
        )}
      </div>
      <ul className="divide-divider border-divider divide-y border-t">
        {puntos.slice(0, vistos).map((p) => {
          const apartado = apartados.has(p.id_externo);
          const r = Math.max(2, Math.sqrt((p.importe ?? 0) / mayor) * 22);
          return (
            <li
              key={p.id_externo}
              className="grid grid-cols-[2.75rem_minmax(0,1fr)] items-start gap-x-4 gap-y-2 px-4 py-3 @min-[44rem]:grid-cols-[2.75rem_minmax(0,1fr)_auto_9rem]"
            >
              <svg viewBox="-22 -22 44 44" aria-hidden="true" className="size-11">
                <circle
                  r={apartado ? Math.max(1, r - 1) : r}
                  className={apartado ? "stroke-muted-foreground fill-none" : "fill-primary"}
                  strokeDasharray="3 4"
                />
              </svg>
              <div className="min-w-0">
                <h4 className="text-tf-lede line-clamp-3 text-pretty">
                  <EnlaceFicha idExterno={p.id_externo} className="hover:underline">
                    {p.titulo ?? "Sin título"}
                  </EnlaceFicha>
                </h4>
                {p.organo && <p className="text-tf-meta text-muted-foreground">{p.organo}</p>}
              </div>
              <p className="text-tf-meta text-muted-foreground col-start-2 @min-[44rem]:col-start-3 @min-[44rem]:text-right">
                <strong className="font-display text-tf-lede tf-tnum text-foreground font-semibold @min-[44rem]:block">
                  {formatCompactCurrency(p.importe)}
                </strong>{" "}
                {importeDe}
              </p>
              <Button
                type="button"
                variant="outline"
                className="col-start-2 justify-self-start max-md:h-11 @min-[44rem]:col-start-4 @min-[44rem]:justify-self-stretch"
                aria-label={`${apartado ? "Volver a contar" : "Apartar"}: ${p.titulo ?? "Sin título"}`}
                onClick={() => onAlternar(p.id_externo)}
              >
                {apartado ? "Volver a contar" : "Apartar"}
              </Button>
            </li>
          );
        })}
      </ul>
      {vistos < puntos.length && <MostrarMas onClick={() => setVistos(vistos + MAS)} />}
    </section>
  );
}
