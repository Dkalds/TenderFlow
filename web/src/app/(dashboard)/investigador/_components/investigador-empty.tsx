"use client";

/**
 * Lo que solo se ve con la consola en blanco: las consultas de ejemplo, una por
 * línea para leerlas de corrido, y qué hace la caja con lo que se escribe, en la
 * línea de «Opciones avanzadas», donde luego va el asistente.
 *
 * Sin adorno de «IA»: la función se nombra, no se decora. Los ejemplos son
 * botones de verdad (antes `Badge` con `role="button"`).
 */

import { ArrowUpRight } from "lucide-react";
import { EJEMPLOS, EJEMPLOS_PREGUNTA } from "../_lib/config-storage";

export function ConsultasDeEjemplo({
  onPick,
  preguntas = false,
}: {
  onPick: (consulta: string) => void;
  /** La frase la lee la IA y responde ella, no el asistente. */
  preguntas?: boolean;
}) {
  return (
    <>
      <section aria-labelledby="investigador-ejemplos" className="min-w-0 basis-full pt-2">
        <h3 id="investigador-ejemplos" className="text-tf-meta text-muted-foreground mb-1 font-medium">
          Prueba con
        </h3>
        <ul className="divide-divider border-divider divide-y border-b">
          {(preguntas ? EJEMPLOS_PREGUNTA : EJEMPLOS).map((ejemplo) => (
            <li key={ejemplo}>
              <button
                type="button"
                onClick={() => onPick(ejemplo)}
                className="group hover:bg-accent focus-visible:ring-ring text-tf-lede -mx-2 flex min-h-11 w-[calc(100%+1rem)] cursor-pointer items-center justify-between gap-3 rounded-md px-2 py-2 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none"
              >
                {ejemplo}
                <ArrowUpRight
                  className="text-muted-foreground group-hover:text-primary size-4 flex-none transition-colors"
                  aria-hidden="true"
                />
              </button>
            </li>
          ))}
        </ul>
      </section>
      <p className="text-tf-meta text-muted-foreground min-w-0 flex-1 basis-72 py-1 text-pretty">
        {preguntas
          ? "Puedes preguntar por tecnología, organismo, empresa, lugar, importe, baja, tarifa y fechas, y seguir afinando con otra frase."
          : "El lugar, el importe o «abiertas» se leen como filtros. Si es una pregunta, el asistente la responde y cita los expedientes que usa."}
      </p>
    </>
  );
}
