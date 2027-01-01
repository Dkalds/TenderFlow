"use client";

/**
 * El papel con la consola en blanco: por dónde empezar. Las consultas de ejemplo, cada una con el
 * dibujo de lo que va a responder, y las búsquedas recientes de la cuenta.
 */

import type { ReactNode } from "react";
import { ArrowRight, History } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { cn } from "@/lib/utils";
import { EJEMPLOS, EJEMPLOS_PREGUNTA } from "../_lib/config-storage";
import { LADOS } from "./sobre-banda";

/** Puntos en columnas: cuántos en cada una, desde `x` y hacia arriba desde `y`. */
const puntos = (columnas: readonly number[], x: number, y: number, paso = 6, alto = 5.4) =>
  columnas.flatMap((n, i) => Array.from({ length: n }, (_, j) => `M${x + i * paso} ${y - j * alto}h0`)).join("");

const APAGADO = "stroke-primary-line";
const MEDIO = "stroke-primary-line-strong";
const SUELO = { className: "stroke-foreground/80", strokeWidth: 2 };
const ABIERTO = { className: "stroke-muted-foreground", strokeWidth: 1.5, strokeDasharray: "2 5" };

/** La viñeta de cada ejemplo, en miniatura: lo que no pasa, apagado; lo que responde, en verde. */
const VINETA: readonly ReactNode[] = [
  <>
    <path d={puntos([1, 3, 4, 3, 1], 18, 35)} className={APAGADO} />
    <path d="M98 53h0M104 53h0M118 53h0" className="stroke-primary" />
    <path d="M4 40H74" {...SUELO} />
    <path d="M74 40H128" {...ABIERTO} />
  </>,
  <>
    <path d={puntos([2, 1, 2, 1], 5, 35) + puntos([2, 3, 1, 2], 107, 35)} className={APAGADO} />
    <path d={puntos([2, 1, 2, 3, 3, 2, 4, 2], 39, 35, 6.5)} className="stroke-primary" />
    <path d="M2 40H34M92 40H130" {...SUELO} />
    <path d="M34 40V50H92V40" className="stroke-primary" strokeWidth="2" />
  </>,
  <>
    <path d={puntos([6], 10, 50, 16, 8)} className="stroke-primary" strokeWidth="7" />
    <path d={puntos([5, 3, 3, 2, 2, 1, 1], 26, 50, 16, 8)} className={MEDIO} strokeWidth="7" />
  </>,
  <>
    <path d="M20 43h0M37 45h0" className={MEDIO} strokeWidth="13" />
    <path d="M50 46h0M29 31h0M42 33h0" className={MEDIO} strokeWidth="9" />
    <path d="M89 35h0" className="stroke-primary" strokeWidth="31" />
    <path d="M113 43h0M110 27h0" className="stroke-primary" strokeWidth="13" />
    <path d="M8 10V52H60V10M70 10V52H124V10" {...SUELO} />
  </>,
  <>
    <path d="M16 34h0M34 34h0M46 34h0M56 34h0" className={APAGADO} strokeWidth="7" />
    <path d="M78 34h0M92 34h0M116 34h0" className="stroke-primary" strokeWidth="7" />
    <path d="M66 14V40" {...ABIERTO} />
    <path d="M4 42H66" {...SUELO} />
    <path d="M66 42H128" {...ABIERTO} />
  </>,
];

function Lista({ titulo, children }: { titulo: string; children: ReactNode }) {
  return (
    <section className={cn(SUPERFICIE_PANEL, "overflow-clip p-0")}>
      <h3 className="font-display text-tf-title px-4 py-3.5">{titulo}</h3>
      <ul className="divide-divider border-divider divide-y border-t">{children}</ul>
    </section>
  );
}

const FILA =
  "group hover:bg-accent focus-visible:ring-ring flex min-h-11 w-full cursor-pointer items-center px-4 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset";

export function EnBlanco({
  onPick,
  history,
  preguntas = false,
  children,
}: {
  onPick: (consulta: string) => void;
  history: string[];
  /** La frase la lee la IA y responde ella, no el asistente. */
  preguntas?: boolean;
  /** «Opciones avanzadas», al lado de los ejemplos. */
  children?: ReactNode;
}) {
  return (
    <div className={cn(LADOS, "grid gap-5 pt-5 lg:grid-cols-[minmax(0,1fr)_23.75rem] lg:items-start")}>
      <Lista titulo="Prueba con">
        {(preguntas ? EJEMPLOS_PREGUNTA : EJEMPLOS).map((ejemplo, i) => (
          <li key={ejemplo}>
            <button type="button" onClick={() => onPick(ejemplo)} className={cn(FILA, "text-tf-lede gap-5 py-2.5")}>
              {preguntas && (
                <svg
                  width="132"
                  height="56"
                  viewBox="0 0 132 56"
                  fill="none"
                  strokeLinecap="round"
                  strokeWidth="5"
                  aria-hidden="true"
                  className="flex-none max-sm:hidden"
                >
                  {VINETA[i]}
                </svg>
              )}
              <span className="min-w-0 flex-1 text-pretty first-letter:uppercase">{ejemplo}</span>
              <ArrowRight className="text-primary size-4.5 flex-none" aria-hidden="true" />
            </button>
          </li>
        ))}
      </Lista>
      <div className="space-y-5">
        {history.length > 0 && (
          <Lista titulo="Búsquedas recientes">
            {history.map((consulta) => (
              <li key={consulta}>
                <button
                  type="button"
                  onClick={() => onPick(consulta)}
                  className={cn(FILA, "text-tf-body gap-3 py-2.5")}
                >
                  <History className="text-muted-foreground size-4 flex-none" aria-hidden="true" />
                  <span className="line-clamp-2 min-w-0">{consulta}</span>
                </button>
              </li>
            ))}
          </Lista>
        )}
        {children}
      </div>
    </div>
  );
}
