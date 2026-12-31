"use client";

/**
 * De qué está hecho un precio (CU-44): lo que cuesta cada línea, lo que queda de
 * margen y lo que se baja del presupuesto, en una barra y en sus filas.
 *
 * Los importes y los porcentajes son los de la API; aquí solo se reparte el ancho.
 */

import * as React from "react";
import type { CosteOferta } from "@/hooks/use-pursuit-costes";
import { CATEGORIAS, type CategoriaCoste } from "@/lib/coste-oferta";
import { cn, formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

type Linea = NonNullable<CosteOferta["lineas"]>[number];

/** El precio que se mira. Sin margen, la API no lo ha calculado a ese precio. */
export interface PrecioMirado {
  precio_eur: number;
  baja?: number | null;
  margen_eur?: number | null;
  margen_pct?: number | null;
}

const COLOR: Record<CategoriaCoste, string> = {
  personal: "fill-rio-5 dark:fill-rio-3",
  subcontratacion: "fill-orilla",
  licencias: "fill-rio-1",
  otros: "fill-cota-skip",
  indirectos: "fill-muted-foreground",
};
const DE_MARGEN = "fill-cumbre-media";

/**
 * La baja de equilibrio a un decimal, siempre hacia abajo: 12,86 % leído como
 * 12,9 % sería una baja a la que ya se pierde dinero. Llega con cuatro
 * decimales; se pasa a entero antes de truncar para no arrastrar el error binario.
 */
const pctHaciaAbajo = (fraccion: number) => formatPercent(Math.floor(Math.round(fraccion * 10_000) / 10) / 10);

/** Lo que se deja de cobrar: rayado, porque no es dinero de nadie. */
function Rayado({ id }: { id: string }) {
  return (
    <pattern id={id} width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="8" height="8" className="fill-muted" />
      <rect width="2" height="8" className="fill-muted-foreground" fillOpacity="0.35" />
    </pattern>
  );
}

function Muestra({ clase }: { clase: string | null }) {
  const id = React.useId();
  return (
    <svg aria-hidden="true" width="14" height="14" className="mt-0.75 flex-none">
      {clase ? null : <Rayado id={id} />}
      <rect width="14" height="14" rx="4" className={clase ?? undefined} fill={clase ? undefined : `url(#${id})`} />
    </svg>
  );
}

/** El ancho de cada parte sobre lo mayor de las tres: el presupuesto, el precio o lo que cuesta. */
function Barra({
  lineas,
  total,
  precio,
  presupuesto,
}: {
  lineas: readonly Linea[];
  total: number;
  precio: number | null;
  presupuesto: number | null;
}) {
  const id = React.useId();
  const entero = Math.max(presupuesto ?? 0, precio ?? 0, total);
  const ancho = (importe: number) => (importe / entero) * 100;
  const antesDe = (i: number) => ancho(lineas.slice(0, i).reduce((suma, linea) => suma + linea.importe_eur, 0));
  return (
    <svg aria-hidden="true" width="100%" height="56" className="block overflow-hidden rounded-md">
      <Rayado id={id} />
      <rect width="100%" height="56" fill={`url(#${id})`} />
      {precio != null && precio > total ? <rect width={`${ancho(precio)}%`} height="56" className={DE_MARGEN} /> : null}
      {lineas.map((linea, i) => (
        <rect
          key={i}
          x={`${antesDe(i)}%`}
          width={`${ancho(linea.importe_eur)}%`}
          height="56"
          className={cn(COLOR[linea.categoria], "stroke-card")}
        />
      ))}
      {/* Cobrando menos de lo que cuesta, hasta dónde llega el precio. */}
      {precio != null && precio < total ? (
        <rect x={`${ancho(precio)}%`} width="3" height="56" className="fill-sol" />
      ) : null}
    </svg>
  );
}

function Fila({
  clase,
  titulo,
  detalle,
  importe,
  alerta,
}: {
  clase: string | null;
  titulo: string;
  detalle: React.ReactNode;
  importe: string | null;
  alerta?: boolean;
}) {
  return (
    <li className="border-divider-subtle grid grid-cols-[auto_minmax(0,1fr)_minmax(6.5rem,auto)] items-start gap-x-3 border-t px-4 py-2.5 md:px-5">
      <Muestra clase={clase} />
      <span className="text-tf-body min-w-0 wrap-anywhere md:grid md:grid-cols-2 md:gap-x-4">
        <strong className="block font-semibold">{titulo}</strong>
        <span className="text-tf-meta text-muted-foreground md:text-tf-body block">{detalle}</span>
      </span>
      {importe ? (
        <strong
          className={cn("tf-tnum font-display text-tf-lede text-right font-semibold", alerta && "text-destructive")}
        >
          {importe}
        </strong>
      ) : null}
    </li>
  );
}

const detalleDe = (linea: Linea) =>
  linea.porcentaje != null
    ? `${CATEGORIAS[linea.categoria]}, ${formatPercent(linea.porcentaje)} del coste directo`
    : `${CATEGORIAS[linea.categoria]}, ${formatNumber(linea.cantidad)} a ${formatNumber(linea.coste_unitario_eur)} €`;

export function BarraComposicion({ coste, precio }: { coste: CosteOferta; precio: PrecioMirado | null }) {
  const { resumen, presupuesto } = coste;
  if (!resumen) return null;
  return (
    <Barra
      lineas={coste.lineas ?? []}
      total={resumen.total_eur}
      precio={precio?.precio_eur ?? null}
      presupuesto={presupuesto.base === "sin_iva" ? (presupuesto.importe_eur ?? null) : null}
    />
  );
}

export function FilasComposicion({ coste, precio }: { coste: CosteOferta; precio: PrecioMirado | null }) {
  const { resumen, presupuesto } = coste;
  const equilibrio = resumen?.baja_equilibrio;
  const margen = precio?.margen_eur ?? null;
  return (
    <ul aria-label="Partes del precio">
      {(coste.lineas ?? []).map((linea, i) => (
        <Fila
          key={i}
          clase={COLOR[linea.categoria]}
          titulo={linea.concepto}
          detalle={detalleDe(linea)}
          importe={formatCurrency(linea.importe_eur)}
        />
      ))}
      {margen != null ? (
        <Fila
          clase={margen < 0 ? "fill-sol" : DE_MARGEN}
          titulo={margen < 0 ? "Pérdida" : "Margen"}
          detalle={precio?.margen_pct != null ? `${formatPercent(precio.margen_pct * 100)} del precio` : null}
          importe={formatCurrency(margen)}
          alerta={margen < 0}
        />
      ) : null}
      {precio?.baja != null && precio.baja > 0 && presupuesto.base === "sin_iva" ? (
        <Fila
          clase={null}
          titulo="Bajada"
          detalle={`Sobre ${formatCurrency(presupuesto.importe_eur)} sin IVA${presupuesto.ambito === "lote" ? ", el presupuesto del lote" : ""}`}
          importe={formatPercent(precio.baja * 100)}
        />
      ) : null}
      {resumen ? (
        <li className="border-divider-subtle text-tf-meta text-muted-foreground flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-t px-4 py-3 md:px-5">
          <span>
            Directo {formatCurrency(resumen.directo_eur)}, indirectos {formatCurrency(resumen.indirectos_eur)}
            {equilibrio == null
              ? null
              : equilibrio < 0
                ? ". Cuesta más que el presupuesto"
                : `. Baja máxima sin perder: ${pctHaciaAbajo(equilibrio)}`}
          </span>
          <span className="text-tf-body text-foreground font-semibold">
            Coste total <span className="tf-tnum">{formatCurrency(resumen.total_eur)}</span>
          </span>
        </li>
      ) : null}
    </ul>
  );
}
