"use client";

import Link from "next/link";
import { RadioTower } from "lucide-react";
import { PanelEmpty, SUPERFICIE_PANEL } from "@/components/console/panel";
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
 */
export function TableroVacio() {
  return (
    // En móvil se desplaza el tablero entero; desde `md`, esta caja.
    <div className="px-4 pt-1 pb-4 max-md:flex-none md:relative md:min-h-0 md:flex-1 md:overflow-y-auto md:px-6">
      <div className={SUPERFICIE_PANEL}>
        <PanelEmpty
          size="pagina"
          title="Todavía no hay oportunidades"
          hint="Convierte una señal del Radar en una oportunidad de equipo para empezar a hacerle seguimiento."
          action={
            <Link href="/radar" className={buttonVariants()}>
              <RadioTower aria-hidden="true" />
              Ir al Radar
            </Link>
          }
          muestra={FASES}
        />
      </div>
    </div>
  );
}
