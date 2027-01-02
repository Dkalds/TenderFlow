"use client";

/**
 * El año dibujado: cada contrato ganado es un estrato que empieza el día en que
 * se ganó y sube lo que vale, y todos llegan hasta hoy. Su altura es lo ganado;
 * la línea blanca, el objetivo.
 *
 * Las alturas vienen en píxeles de escritorio (`_lib/cumbre.ts`) y `--e` las
 * encoge en móvil; `--hoy` es la parte del ancho que ocupa el año hasta hoy. Las
 * dos las pone `cumbre-direccion.tsx`.
 */
import * as React from "react";
import Link from "next/link";
import { Flag } from "lucide-react";

import { medidas } from "@/lib/medidas";
import { cn, formatCurrency } from "@/lib/utils";
import {
  ANCHO_CERRADO,
  DIANA_MINIMA,
  diaYMes,
  dinero,
  rotulosDeMeses,
  type Contrato,
  type Estrato,
  type Montana,
  type RotuloMes,
} from "../../_lib/cumbre";

/** Lo que asoma la línea de hoy por encima de lo más alto: el objetivo rotulado y su propia etiqueta. */
const SOBRE_LA_CIMA = 62;
/** Alto a partir del cual cabe el nombre dentro del estrato. */
const CON_NOMBRE = 28;

export const px = (alto: number) => `calc(var(--e) * ${alto.toFixed(1)}px)`;
export const nombreDe = (contrato: Contrato) => contrato.cliente ?? contrato.titulo;

/**
 * Se abre desde aquí el que se puede acertar, y solo donde se ve su nombre. Los
 * demás se dicen igual, y se abren uno a uno en «¿Qué pasó con cada una?».
 */
function EstratoGanado({ estrato }: { estrato: Estrato }) {
  const { contrato, tono } = estrato;
  // Empieza por lo que se ve, nombre e importe: es lo que dice quien maneja la página por voz.
  const texto = [
    nombreDe(contrato),
    formatCurrency(contrato.importe_eur),
    contrato.tecnologia,
    contrato.fecha ? `ganada el ${diaYMes(contrato.fecha)}` : null,
  ]
    .filter(Boolean)
    .join(", ");
  // Dos de separación entre estratos no se pulsan.
  const pulsable = estrato.alto >= DIANA_MINIMA + 2;
  return (
    <li
      className="group/estrato absolute"
      ref={medidas({
        // Uno ganado hoy mismo también se ve.
        left: `min(${estrato.inicio.toFixed(4)} * var(--hoy), var(--hoy) - 0.75rem)`,
        right: "calc(100% - var(--hoy))",
        bottom: px(estrato.suelo),
        height: `max(1px, ${px(estrato.alto)} - 2px)`,
      })}
    >
      {pulsable ? (
        <Link
          href={`/oportunidades/${contrato.pursuit_id}`}
          aria-label={texto}
          className={cn(
            "@container relative block h-full rounded-tl-sm hover:brightness-110 focus-visible:z-10 max-lg:hidden",
            tono.claro ? "text-foreground" : "text-rail [--ring:var(--rail)]",
          )}
          ref={medidas({ background: tono.background })}
        >
          {estrato.alto >= CON_NOMBRE ? (
            <span className="text-tf-body hidden h-full items-center gap-2 px-3 @min-[6rem]:flex">
              <span className="min-w-0 truncate font-semibold">{nombreDe(contrato)}</span>
              <span className="tf-tnum hidden flex-none @min-[14rem]:inline">{dinero(contrato.importe_eur)}</span>
            </span>
          ) : null}
        </Link>
      ) : null}
      <span
        className={cn("block h-full rounded-tl-sm hover:brightness-110", pulsable && "lg:hidden")}
        ref={medidas({ background: tono.background })}
      >
        <span className="sr-only">{texto}</span>
      </span>
      <Rotulo contrato={contrato} />
    </li>
  );
}

/** Quién, cuánto y cuándo, encima del estrato que se mira: los finos no llevan nombre dentro. */
function Rotulo({ contrato }: { contrato: Contrato }) {
  const pie = [dinero(contrato.importe_eur), contrato.tecnologia, contrato.fecha ? diaYMes(contrato.fecha) : null];
  return (
    <div
      aria-hidden="true"
      className="bg-sol-foreground text-tf-body text-foreground pointer-events-none absolute bottom-[calc(100%+0.5rem)] left-[min(0px,100%-17rem)] z-30 hidden w-64 rounded-md px-3 py-2 lg:group-focus-within/estrato:block lg:group-hover/estrato:block"
    >
      <p className="truncate font-semibold">{nombreDe(contrato)}</p>
      <p className="tf-tnum text-muted-foreground">{pie.filter(Boolean).join(" · ")}</p>
    </div>
  );
}

/** El objetivo, por delante de todo lo demás. La bandera se llena al alcanzarlo. */
export function LineaObjetivo({ objetivo, alto, llega = false }: { objetivo: number; alto: number; llega?: boolean }) {
  return (
    <div
      aria-hidden="true"
      className="bg-foreground ring-rail pointer-events-none absolute right-0 left-0 z-20 h-0.5 ring-1 lg:left-[58%]"
      ref={medidas({ bottom: px(alto) })}
    >
      <span className="bg-rail text-foreground text-tf-lede absolute bottom-0.5 left-3 flex items-end gap-1.5 rounded-t-sm pr-2 lg:left-0">
        <Flag className={cn("-mb-px size-7 flex-none", llega && "fill-sol")} strokeWidth={1.75} />
        <span className="pb-1.5 whitespace-nowrap">Objetivo, {dinero(objetivo)}</span>
      </span>
    </div>
  );
}

/** Los meses al pie. En móvil, solo dónde empieza y dónde acaba el año. */
export function Calendario({ meses }: { meses: readonly RotuloMes[] }) {
  return (
    <div
      aria-hidden="true"
      className="bg-cumbre-meses text-muted-foreground text-tf-meta absolute inset-x-0 bottom-0 flex h-7 items-center justify-between px-4 lg:h-9"
    >
      <span className="lg:hidden">enero</span>
      <span className="lg:hidden">diciembre</span>
      {meses.map((mes) => (
        <span key={mes.texto} className="absolute hidden pl-2.5 lg:inline" ref={medidas({ left: `${mes.x}%` })}>
          {mes.texto}
        </span>
      ))}
    </div>
  );
}

export function MontanaDelAnio({
  montana,
  hoy,
  cerrado = false,
  objetivo,
  llega,
  children,
}: {
  montana: Montana;
  /** `2026-10-15`, o el 31 de diciembre de un año cerrado. */
  hoy: string;
  /** Un año que ya acabó: lo ganado ocupa todo el ancho y no hay línea de hoy. */
  cerrado?: boolean;
  objetivo: number | null;
  /** Si con lo ganado y lo que se supone se alcanza el objetivo: la bandera se llena. */
  llega: boolean;
  /** Lo que va a la derecha de hoy, sobre lo ganado. */
  children?: React.ReactNode;
}) {
  const { altoObjetivo } = montana;
  const pendiente = montana.ofertas.reduce((total, oferta) => total + oferta.importe_eur * montana.escala, 0);
  const cima = Math.max(altoObjetivo ?? 0, montana.altoGanado + pendiente);
  return (
    <div
      className="relative h-[calc(var(--e)*var(--cima)+5.75rem)] overflow-hidden lg:absolute lg:inset-0 lg:h-auto"
      ref={medidas({ "--cima": `${cima}px` })}
    >
      <div className="absolute inset-x-0 top-0 bottom-7 lg:bottom-9">
        <div
          aria-hidden="true"
          className="bg-cumbre-base absolute right-0 bottom-0 left-(--hoy)"
          ref={medidas({ height: px(montana.altoGanado) })}
        />
        {montana.estratos.length > 0 ? (
          <ol aria-label={`Contratos ganados en ${hoy.slice(0, 4)}, del primero al último`}>
            {montana.estratos.map((estrato) => (
              <EstratoGanado key={estrato.contrato.pursuit_id} estrato={estrato} />
            ))}
          </ol>
        ) : null}
        {children}
        {altoObjetivo != null && objetivo != null ? (
          <LineaObjetivo objetivo={objetivo} alto={altoObjetivo} llega={llega} />
        ) : null}
        {cerrado ? null : (
          <div
            aria-hidden="true"
            className="bg-sol pointer-events-none absolute bottom-0 left-(--hoy) z-20 -ml-px w-[3px]"
            ref={medidas({ height: `calc(${px(cima)} + ${SOBRE_LA_CIMA}px)` })}
          >
            <span className="bg-sol text-sol-foreground text-tf-body absolute top-0 right-full flex h-6.5 items-center rounded-l-sm px-2.5 font-semibold whitespace-nowrap">
              Hoy<span className="max-lg:hidden">, {diaYMes(hoy)}</span>
            </span>
          </div>
        )}
      </div>
      <Calendario meses={rotulosDeMeses(hoy, cerrado ? ANCHO_CERRADO : undefined)} />
    </div>
  );
}
