"use client";

import * as React from "react";
import { MARCO } from "@/components/layout/marco";
import { FraseBanda } from "@/components/layout/banda";
import { useMediaQuery } from "@/hooks/use-media-query";
import { esTerminal } from "@/hooks/use-pursuits";
import { useValoresAnimados } from "@/hooks/use-valores-animados";
import { cn } from "@/lib/utils";
import { SIN_FRENTE } from "../_lib/fases-ficha";
import type { Frase } from "../_lib/frase-fase";
import { cauce, LIENZO, terreno, type Perfil } from "../_lib/rio-ficha";
import { CifrasFicha } from "./cifras-ficha";
import { useFicha } from "./ficha-contexto";

/** De la orilla al fondo. */
const CAPAS = [
  [0, "fill-rio-1"],
  [9, "fill-rio-2"],
  [18, "fill-rio-3"],
  [27, "fill-rio-4"],
] as const;
const CURVAS = [
  [20, 0.2],
  [44, 0.13],
  [74, 0.09],
  [110, 0.06],
] as const;

/**
 * El río de la ficha. Es dibujo: lo que dice está escrito en la frase, en los
 * rótulos de encima y en el detalle de debajo.
 */
function Rio({ perfil, frente, children }: { perfil: Perfil; frente: number; children?: React.ReactNode }) {
  const { rio } = useFicha();
  const pintado = useValoresAnimados([...perfil, frente], rio);
  const anchos = pintado.slice(0, -1);
  const agua = pintado[pintado.length - 1];
  const id = React.useId();
  const orilla = cauce(anchos);
  return (
    <svg
      aria-hidden="true"
      viewBox={`0 0 ${LIENZO.ancho} ${LIENZO.alto}`}
      preserveAspectRatio="none"
      className="absolute inset-0 size-full"
    >
      <clipPath id={id}>
        <rect x="-12" y="0" width={Math.max(0, agua + 12)} height={LIENZO.alto} />
      </clipPath>
      {CURVAS.map(([lejos, opacidad]) => (
        <path
          key={lejos}
          d={terreno(anchos, lejos)}
          fill="none"
          className="stroke-orilla"
          strokeOpacity={opacidad}
          vectorEffect="non-scaling-stroke"
        />
      ))}
      {agua < SIN_FRENTE ? (
        // El cauce por delante está hecho, pero todavía no lleva agua.
        <path
          d={orilla}
          className="fill-rail-hover stroke-orilla"
          strokeOpacity="0.55"
          strokeWidth="1.5"
          strokeDasharray="5 6"
          vectorEffect="non-scaling-stroke"
        />
      ) : null}
      <g clipPath={`url(#${id})`}>
        <path
          d={orilla}
          fill="none"
          className="stroke-orilla"
          strokeWidth="4"
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
        />
        {CAPAS.map(([hondo, clase]) => (
          <path key={hondo} d={hondo ? cauce(anchos, hondo) : orilla} className={clase} />
        ))}
      </g>
      {children}
    </svg>
  );
}

/** El alto de `LIENZO`, pegado al pie de la escena. */
const LIENZO_AL_PIE = "absolute inset-x-0 bottom-0 h-[24.125rem]";

/**
 * El mismo río tumbado donde no cabe el lienzo entero: una franja con el agua y
 * lo que va pegado a ella. El lienzo se sale por los lados para no encoger tanto,
 * salvo que lo de los bordes también cuente (`entera`).
 */
export function FranjaRio({
  perfil,
  frente = SIN_FRENTE,
  agua,
  entera = false,
  children,
}: {
  perfil: Perfil;
  frente?: number;
  agua?: React.ReactNode;
  entera?: boolean;
  children?: React.ReactNode;
}) {
  return (
    <div className="relative h-53 overflow-hidden">
      <div className={cn("absolute -top-42 h-[24.125rem]", entera ? "inset-x-0" : "-left-[8%] w-[120%]")}>
        <Rio perfil={perfil} frente={frente}>
          {agua}
        </Rio>
        <div className="pointer-events-none absolute inset-0">{children}</div>
      </div>
    </div>
  );
}

/** Lo que manda a la izquierda y lo que lo acompaña a la derecha; por debajo de `xl`, uno tras otro. */
export const DOS_COLUMNAS = "grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_23.25rem]";

/** La mitad de abajo: el detalle, en tarjetas. */
export function Detalle({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-col gap-4 px-4 pt-4 pb-10 md:px-6">{children}</div>;
}

/**
 * La mitad de arriba de una vista: qué pasa, en dos líneas, y el río que lo
 * enseña. Desde `lg` el río va tumbado con su dibujo encima; en móvil baja por
 * la izquierda (`estrecho`), y en tableta, donde no cabe ninguno de los dos, la
 * frase y el detalle lo dicen todo.
 */
export function Escena({
  frase,
  sub,
  acciones,
  perfil,
  frente = SIN_FRENTE,
  agua,
  dibujo,
  rotulado = false,
  tableta: enTableta,
  estrecho,
}: {
  frase: Frase;
  /** Qué se está mirando o de dónde sale, debajo de la frase. */
  sub?: React.ReactNode;
  acciones?: React.ReactNode;
  perfil: Perfil;
  /** Hasta dónde llega el agua. */
  frente?: number;
  /** Lo que se dibuja dentro del río, en el mismo SVG. */
  agua?: React.ReactNode;
  /** Rótulos y controles sobre el río tumbado. */
  dibujo?: React.ReactNode;
  /** El dibujo lleva rótulos por encima del agua también bajo las acciones: les guarda el sitio. */
  rotulado?: boolean;
  /** Lo que en tableta no puede faltar aunque no haya dibujo. */
  tableta?: React.ReactNode;
  estrecho?: React.ReactNode;
}) {
  const { pursuit, vista } = useFicha();
  const ancho = useMediaQuery("(min-width: 64rem)");
  const tableta = useMediaQuery("(min-width: 48rem)");
  return (
    <div className={cn(MARCO, "relative overflow-hidden")}>
      {ancho ? (
        <div className={LIENZO_AL_PIE}>
          <Rio perfil={perfil} frente={frente}>
            {agua}
          </Rio>
        </div>
      ) : null}
      {/* El relleno de abajo guarda el sitio del río: con un título largo crece la escena, no se pisan. */}
      <div
        className={cn(
          "relative flex flex-wrap items-start justify-between gap-x-8 gap-y-4 px-4 pt-4 pb-5 md:px-7 lg:min-h-[24.125rem] lg:flex-nowrap",
          // Por debajo de `xl` la fila de acciones llega hasta el rótulo del dique.
          rotulado ? "lg:pb-54" : acciones ? "lg:pb-54 xl:pb-41" : "lg:pb-58",
        )}
      >
        <div className="min-w-0 lg:max-w-[64%] lg:min-w-[60%]">
          {/* Cerrada, ya no espera nada de nadie. */}
          <FraseBanda {...frase} espera={frase.espera && !esTerminal(pursuit.status)} />
          <h1
            className={cn(
              "text-tf-body mt-2 max-w-[62ch] font-normal wrap-anywhere",
              vista === "resumen" ? "lg:text-tf-lede line-clamp-2 lg:font-normal" : "text-rail-muted line-clamp-1",
            )}
          >
            {pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`}
          </h1>
          {sub ? <div className="text-tf-body mt-1">{sub}</div> : null}
          {acciones ? (
            <div id="ficha-acciones" tabIndex={-1} className="mt-3 flex flex-wrap items-center gap-2 outline-none">
              {acciones}
            </div>
          ) : null}
        </div>
        <CifrasFicha pursuit={pursuit} />
      </div>
      {ancho ? (
        <div className={cn(LIENZO_AL_PIE, "pointer-events-none")}>{dibujo}</div>
      ) : tableta ? (
        enTableta
      ) : (
        estrecho
      )}
    </div>
  );
}
