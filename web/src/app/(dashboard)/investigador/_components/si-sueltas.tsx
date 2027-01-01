"use client";

/** La salida de un cero: qué filtro soltar y cuántos contratos habría sin él. */

import { ArrowRight } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { cn } from "@/lib/utils";
import { pila } from "../_lib/criba";
import { contratos } from "../_lib/frases";
import { Granos } from "./granos";

export interface Salida {
  clave: string;
  titulo: string;
  cuantos: number;
  onElegir: () => void;
}

/** De más, el montón solo diría que son muchos. */
const TOPE_MONTON = 220;
const PASO = 5.2;

function Monton({ n }: { n: number }) {
  const { columnas, alto, granos } = pila(Math.min(n, TOPE_MONTON), 0.5);
  const ancho = columnas * PASO + 6;
  const altura = Math.max(48, alto * PASO + 4);
  return (
    <svg
      viewBox={`${-ancho / 2} ${-altura} ${ancho} ${altura}`}
      aria-hidden="true"
      className="h-12 w-24 flex-none max-sm:hidden"
    >
      <Granos
        granos={granos.map(({ x, y }) => ({ x: x * PASO, y: -3 - y * PASO }))}
        grosor={4.4}
        className="stroke-primary"
      />
    </svg>
  );
}

export function SiSueltas({ salidas }: { salidas: readonly Salida[] }) {
  return (
    <section aria-labelledby="investigador-sueltas">
      <h3 id="investigador-sueltas" className="font-display text-tf-title mb-2.5">
        Si sueltas una condición
      </h3>
      <ul className="grid gap-3 sm:grid-cols-[repeat(auto-fit,minmax(18rem,1fr))]">
        {salidas.map(({ clave, titulo, cuantos, onElegir }) => (
          <li key={clave}>
            <button
              type="button"
              onClick={onElegir}
              className={cn(
                SUPERFICIE_PANEL,
                "group hover:border-primary-line focus-visible:ring-ring flex min-h-19 w-full cursor-pointer items-center gap-4 px-4 py-3 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none",
              )}
            >
              <Monton n={cuantos} />
              <span className="min-w-0 flex-1">
                <span className="text-tf-lede block">{titulo}</span>
                <span className="text-tf-meta text-muted-foreground tf-tnum block">{contratos(cuantos)}</span>
              </span>
              <ArrowRight aria-hidden="true" className="text-primary size-4 flex-none" />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
