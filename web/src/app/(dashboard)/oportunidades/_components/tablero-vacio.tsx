"use client";

import Link from "next/link";
import { RadioTower } from "lucide-react";
import { PanelEmpty } from "@/components/console/panel";
import { buttonVariants } from "@/components/ui/button";
import { FASES } from "../_lib/fases";

/**
 * El vacío de la pantalla entera: no hay ninguna oportunidad todavía.
 *
 * Distinto del vacío de una columna, que dice que esa fase está libre. Aquí lo
 * que falta es el primer paso del producto, así que lo único que se ofrece es
 * el camino para darlo (el botón primario: es ese primer paso).
 *
 * Debajo va el recorrido que hará la primera: las fases del tablero y lo que
 * significa cada una. Son las reales, no tarjetas de ejemplo, que se
 * confundirían con oportunidades de alguien (ADR-014).
 *
 * `PanelEmpty` ya lleva `role="status"`: sustituye a los esqueletos de carga,
 * y pasar de «cargando» a «no hay nada» es un cambio que el lector tiene que
 * oír.
 */
export function TableroVacio() {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-6 overflow-y-auto p-6 md:p-10">
      <PanelEmpty
        title="Todavía no hay oportunidades"
        hint="Convierte una señal del Radar en una oportunidad de equipo para empezar a hacerle seguimiento."
        action={
          <Link href="/radar" className={buttonVariants({ size: "sm" })}>
            <RadioTower aria-hidden="true" />
            Ir al Radar
          </Link>
        }
      />
      <ol
        aria-label="Fases de una oportunidad"
        className="grid w-full max-w-5xl gap-x-0 gap-y-3 md:grid-cols-3 xl:grid-cols-6"
      >
        {FASES.map((fase, indice) => (
          <li key={fase.key} className="flex gap-3 md:flex-col md:gap-2">
            <span aria-hidden="true" className="flex flex-none items-center">
              <span
                className={
                  indice === 0
                    ? "bg-primary h-2.5 w-2.5 flex-none rounded-full"
                    : "border-primary-line-strong bg-card h-2.5 w-2.5 flex-none rounded-full border-2"
                }
              />
              {/* La línea solo une fases que se ven en la misma fila. */}
              {indice < FASES.length - 1 && (
                <span className="bg-divider hidden h-px flex-1 xl:block" />
              )}
            </span>
            <span className="min-w-0 pr-4">
              <span className="block text-tf-meta font-semibold">{fase.titulo}</span>
              <span className="text-muted-foreground mt-0.5 block text-tf-micro">{fase.descripcion}</span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
