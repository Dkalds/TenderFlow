"use client";

/**
 * Lo que solo se ve con la consola en blanco: las consultas de ejemplo y qué
 * hace la caja con lo que se escribe, en la línea de «Opciones avanzadas», donde
 * luego va el asistente.
 *
 * Sin adorno de «IA»: la función se nombra, no se decora. Los ejemplos son
 * botones de verdad (antes `Badge` con `role="button"`).
 */

import { EJEMPLOS } from "../_lib/config-storage";

export function ConsultasDeEjemplo({ onPick }: { onPick: (consulta: string) => void }) {
  return (
    <section aria-labelledby="investigador-ejemplos" className="min-w-0 grow basis-64 py-1.5">
      <h2 id="investigador-ejemplos" className="text-tf-meta text-muted-foreground mb-2 font-semibold">
        Prueba con
      </h2>
      <div className="flex flex-wrap gap-2">
        {EJEMPLOS.map((ejemplo) => (
          <button
            key={ejemplo}
            type="button"
            onClick={() => onPick(ejemplo)}
            className="tf-pressable border-divider bg-card text-tf-meta hover:bg-primary-hover focus-visible:ring-ring rounded-md border px-3 py-1.5 text-left focus-visible:ring-2 focus-visible:outline-none"
          >
            {ejemplo}
          </button>
        ))}
      </div>
      <p className="text-tf-meta text-muted-foreground mt-3">
        El lugar, el importe o «abiertas» se leen como filtros. Si es una pregunta, el asistente la responde y cita los
        expedientes que usa.
      </p>
    </section>
  );
}
