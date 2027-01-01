"use client";

/** Un recuento dibujado, y la tabla o el panel de cualquier cifra, que lleva a sus contratos. */

import { useMemo, type ReactNode } from "react";
import { Panel, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn, formatNumber } from "@/lib/utils";
import { montonEn } from "../_lib/criba";
import { CIFRA } from "../_lib/ficha";
import { contratos } from "../_lib/frases";
import type { Cifra, Salida } from "./apartar";
import { DibujoColumnas } from "./dibujo-columnas";
import { Escala, Granos } from "./granos";

export function PapelCifras({
  salida,
  cifras,
  porAnio,
  onContratos,
}: {
  salida: Salida;
  cifras: readonly Cifra[];
  porAnio: boolean;
  /** Los contratos de un año, o todos los de la cifra. */
  onContratos: (anio?: number | null) => void;
}) {
  const { titulo, dice } = CIFRA[salida];
  const valor = (n: number | null) => (n == null ? "—" : dice(n));
  // En un recuento, la cifra ya es el número de contratos.
  const conBase = salida !== "recuento";
  if (porAnio) {
    return (
      <div className={cn(SUPERFICIE_PANEL, "relative overflow-x-auto p-0")}>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="pl-4">Año</TableHead>
              <TableHead className="text-right">{titulo}</TableHead>
              {conBase && <TableHead className="pr-4 text-right">Contratos</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {cifras.map(({ anio, valor: n, contratos: cuantos }) => (
              <TableRow key={anio}>
                <TableCell className="pl-4">
                  <button
                    type="button"
                    onClick={() => onContratos(anio)}
                    className="decoration-divider hover:text-primary hover:decoration-primary focus-visible:ring-ring cursor-pointer rounded-sm text-left font-medium underline underline-offset-2 focus-visible:ring-2 focus-visible:outline-none"
                  >
                    {anio}
                  </button>
                </TableCell>
                <TableCell numeric className={cn("font-semibold", !conBase && "pr-4")}>
                  {valor(n)}
                </TableCell>
                {conBase && (
                  <TableCell numeric className="pr-4">
                    {formatNumber(cuantos)}
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    );
  }
  const [cifra] = cifras;
  return (
    <Panel className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <p className="text-tf-meta text-muted-foreground">{titulo}</p>
        <p className="tf-tnum font-display text-tf-hero font-semibold">{valor(cifra.valor)}</p>
        {conBase && (
          <p className="text-tf-meta text-muted-foreground mt-1">
            {cifra.contratos === 1 ? "De 1 contrato" : `De ${formatNumber(cifra.contratos)} contratos`}
          </p>
        )}
      </div>
      <Button type="button" variant="outline" className="max-md:h-11" onClick={() => onContratos()}>
        Ver los contratos
      </Button>
    </Panel>
  );
}

export function ColumnasPorAnio({
  cifras,
  elegido,
  onElegir,
  children,
}: {
  cifras: readonly Cifra[];
  elegido: string;
  onElegir: (anio: string) => void;
  children: ReactNode;
}) {
  const columnas = useMemo(
    () =>
      cifras
        .map(({ anio, contratos: n }) => ({
          clave: String(anio),
          nombre: String(anio),
          cifra: formatNumber(n),
          dice: `${anio}: ${contratos(n)}`,
          contratos: n,
          importe: null,
        }))
        .reverse(),
    [cifras],
  );
  return (
    <DibujoColumnas columnas={columnas} titular="izquierda" elegida={elegido} onElegir={onElegir}>
      {children}
    </DibujoColumnas>
  );
}

/** Los contratos de un recuento, en un solo montón. */
export function Monton({ n }: { n: number }) {
  const { cada, paso, resto } = useMemo(
    () => montonEn(n, { ancho: 410, alto: 190, paso: n > 130 ? 6 : 11, esbeltez: 0.45 }),
    [n],
  );
  return (
    <div>
      <svg viewBox="0 0 416 196" aria-hidden="true" className="w-full">
        <Granos
          granos={resto.map(({ x, y }) => ({ x: 208 + x, y: 194 - paso / 2 - y }))}
          grosor={paso * 0.82}
          className="stroke-orilla"
        />
      </svg>
      <Escala cada={cada} className="text-rail-muted text-center" />
    </div>
  );
}
