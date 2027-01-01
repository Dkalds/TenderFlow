"use client";

/** Cuánto suma cada año: un vaso por año, y dentro una burbuja por contrato con su importe de tamaño. */

import { useMemo, type ReactNode } from "react";
import { nombreCortoOrgano } from "@/lib/organo";
import { cn, formatCompactCurrency } from "@/lib/utils";
import { llenarVasos } from "../_lib/burbujas";
import type { Punto } from "../_lib/criba";
import { enBurbuja } from "../_lib/nombres";
import { Franja, Lienzo, Malla, Rotulo } from "./granos";

const ANCHO = 1292;
/** Lo que ocupa el titular. Hasta seis vasos caben a su lado; más, van debajo. */
const TITULAR = 600;
const MAX_VASO = 330;
const SEPARACION = 24;
/** Por debajo, el importe no cabe dentro. */
const RADIO_ROTULO = 22;
const LETRA = 6.6;

export interface Vaso {
  clave: string;
  /** El año, o nada si es la suma entera. */
  nombre: string | null;
  cifra: string;
  /** Los que suman. */
  total: number;
  /** De mayor a menor; si no caben todos, los mayores. */
  puntos: readonly Punto[];
}

export function DibujoVasos({
  vasos,
  elegido,
  onElegir,
  apartados,
  children,
}: {
  vasos: readonly Vaso[];
  elegido: string | null;
  onElegir: (clave: string) => void;
  /** Los que no cuentan en la suma. */
  apartados: ReadonlySet<string>;
  /** El titular. */
  children: ReactNode;
}) {
  const n = vasos.length;
  const aUnLado = n <= 6;
  const [alto, suelo, hondo] = aUnLado ? [364, 324, 262] : [420, 380, 176];
  const sitio = (aUnLado ? ANCHO - TITULAR : ANCHO) - SEPARACION * (n - 1);
  const ancho = Math.min(MAX_VASO, sitio / n);
  const x0 = ANCHO - n * ancho - (n - 1) * SEPARACION;
  const izquierda = (i: number) => x0 + i * (ancho + SEPARACION);
  const recortado = vasos.find((v) => v.puntos.length < v.total);

  const burbujas = useMemo(
    () =>
      llenarVasos(
        vasos.map((v) => v.puntos.map((dato) => ({ dato, importe: dato.importe ?? 0 }))),
        { ancho, alto: hondo },
      ),
    [vasos, ancho, hondo],
  );
  const medidas = { ancho: ANCHO, alto };
  const puestas = vasos.flatMap(({ clave }, i) =>
    burbujas[i].map(({ dato, x, y, r }) => ({
      // Un contrato con lotes puede poner algo en varios años.
      clave: `${clave} ${dato.id_externo}`,
      punto: dato,
      x: izquierda(i) + x,
      y: suelo - 2 - y,
      r,
      activo: clave === elegido,
      apartado: apartados.has(dato.id_externo),
    })),
  );

  return (
    <Lienzo
      titular={children}
      sitioTitular="max-w-[44%]"
      className={aUnLado ? "aspect-[1292/364]" : "aspect-[1292/420]"}
    >
      <svg
        viewBox={`0 0 ${ANCHO} ${alto}`}
        aria-hidden="true"
        fill="none"
        className="absolute size-full overflow-visible"
      >
        <Malla
          d={vasos.map((_, i) => `M${izquierda(i)} ${suelo - hondo}V${suelo}h${ancho}V${suelo - hondo}`).join("")}
        />
        {puestas.map(({ clave, punto, x, y, r, activo, apartado }) => (
          <circle
            key={clave}
            cx={x}
            cy={y}
            r={apartado ? Math.max(1, r - 1) : r}
            className={apartado ? "stroke-sol" : activo ? "fill-orilla" : "fill-rio-1"}
            {...(apartado && { strokeWidth: 1.5, strokeDasharray: "3 5" })}
          >
            <title>{`${punto.organo ?? "Sin órgano"}. ${formatCompactCurrency(punto.importe)}`}</title>
          </circle>
        ))}
      </svg>

      {recortado && (
        <p className="text-tf-meta text-rail-muted absolute top-0 right-0">
          Se dibujan los {recortado.puntos.length} mayores{n > 1 && " de cada año"}
        </p>
      )}

      <div aria-hidden="true" className="text-tf-micro text-center font-semibold">
        {puestas.map(({ clave, punto, x, y, r, activo, apartado }) => {
          if (r < RADIO_ROTULO) return null;
          const lineas = punto.organo
            ? enBurbuja(nombreCortoOrgano(punto.organo), Math.floor((2 * r - 8) / LETRA))
            : [];
          return (
            <Rotulo
              key={clave}
              x={x}
              y={y}
              {...medidas}
              className={cn("-translate-1/2", apartado ? "text-sol" : activo && "text-rail")}
            >
              {lineas.map((linea) => (
                <span key={linea} className="block leading-tight">
                  {linea}
                </span>
              ))}
              <span className={cn("block leading-tight", lineas.length > 0 && "font-medium")}>
                {formatCompactCurrency(punto.importe).replace(/\s*€$/, "")}
              </span>
            </Rotulo>
          );
        })}
      </div>

      {vasos.map(({ clave, nombre, cifra }, i) => (
        <Franja key={clave} x={izquierda(i)} w={ancho} ancho={ANCHO}>
          <div className="flex size-full flex-col justify-end">
            {nombre === null ? (
              <p className="text-tf-meta py-1.5 text-center">{cifra}</p>
            ) : (
              <button
                type="button"
                aria-pressed={clave === elegido}
                onClick={() => onElegir(clave)}
                className="text-tf-meta focus-visible:ring-sol pointer-events-auto flex min-h-9 cursor-pointer flex-wrap items-center justify-center gap-x-2 rounded-sm focus-visible:ring-2 focus-visible:outline-none"
              >
                <span
                  className={cn(
                    "font-display text-tf-lede rounded-md px-2 font-semibold",
                    clave === elegido && "bg-rail-foreground text-rail",
                  )}
                >
                  {nombre}
                </span>
                {cifra}
              </button>
            )}
          </div>
        </Franja>
      ))}
    </Lienzo>
  );
}
