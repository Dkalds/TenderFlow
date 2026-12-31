"use client";

/**
 * La oferta elegida y a quién pasársela. Pasar una oferta es cambiar el
 * responsable de las tareas que le quedan a esa persona en estas semanas: el
 * responsable de la oportunidad sigue siendo el que era.
 */
import * as React from "react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { useActualizarTarea } from "@/hooks/use-pursuit-tasks";
import { toast } from "@/lib/toast";
import { cn, formatNumber } from "@/lib/utils";
import { cabe, cierra, horas, nombreOferta, type Bloque, type Columna, type Persona } from "../../_lib/equipo";

export function PasarOferta({
  bloque,
  columna,
  personas,
  onPasada,
}: {
  bloque: Bloque;
  columna: Columna;
  personas: Persona[];
  onPasada: (userId: number) => void;
}) {
  const actualizar = useActualizarTarea();
  const [pasando, pasar] = React.useTransition();
  const titular = React.useRef<HTMLHeadingElement>(null);
  const otras = personas.filter(({ user_id }) => user_id !== columna.user_id);
  const { ofertas } = bloque;
  const unica = ofertas.length === 1 ? ofertas[0] : null;
  const nombre = unica ? nombreOferta(unica) : `${formatNumber(ofertas.length)} ofertas pequeñas`;

  const asignar = async (userId: number | null): Promise<boolean> => {
    // shortcut: una petición por tarea, hasta que haya ofertas con decenas; entonces, un endpoint que las pase de una vez.
    for (const { pursuit_id: pursuitId, tareas } of ofertas) {
      for (const taskId of tareas) {
        try {
          await actualizar.mutateAsync({
            pursuitId,
            taskId,
            ...(userId == null ? { limpiar_responsable: true } : { responsable_user_id: userId }),
          });
        } catch {
          // El fallo lo avisa el global de mutaciones; las que ya pasaron se ven en el dibujo.
          return false;
        }
      }
    }
    return true;
  };
  const pasarA = (persona: Persona) =>
    pasar(async () => {
      if (!(await asignar(persona.user_id))) return;
      onPasada(persona.user_id);
      // El botón pulsado desaparece: ya la lleva esa persona.
      titular.current?.focus({ preventScroll: true });
      toast.success(`${nombre}: ahora ${unica ? "la" : "las"} lleva ${persona.nombre}`, {
        action: { label: "Deshacer", onClick: () => void asignar(columna.user_id) },
      });
    });

  return (
    <section
      aria-label="Oferta elegida"
      aria-busy={pasando || undefined}
      className="dark bg-rail text-foreground flex flex-col gap-x-7 gap-y-4 rounded-xl px-4 py-4 [--ring:var(--sol)] md:px-5 lg:flex-row lg:items-center"
    >
      <div role="status" className="min-w-0 lg:min-w-72 lg:flex-1">
        <h3 ref={titular} tabIndex={-1} className="font-display text-tf-title font-semibold outline-none">
          {nombre}, {horas(bloque.horas)}
        </h3>
        <p className="text-tf-body">
          {columna.user_id == null ? "No la lleva nadie." : `La lleva ${columna.nombre}.`} Cierra {cierra(bloque.dias)}.
        </p>
        <p className="text-tf-body flex flex-wrap gap-x-4">
          {ofertas.map((oferta) => (
            <Link
              key={oferta.pursuit_id}
              href={`/oportunidades/${oferta.pursuit_id}#tareas-oferta`}
              className="diana-tactil max-w-full truncate underline underline-offset-2 hover:decoration-2"
            >
              {unica ? oferta.titulo : `${nombreOferta(oferta)}, ${formatNumber(oferta.horas)} h`}
            </Link>
          ))}
        </p>
      </div>
      {otras.length > 0 ? (
        <div
          role="group"
          aria-label="Pasar esta oferta a"
          className="flex flex-wrap items-center gap-2 max-md:grid max-md:grid-cols-2"
        >
          <span className="text-tf-body mr-1.5 max-md:col-span-2">
            {columna.user_id == null ? "Dársela a" : "Pasar a"}
          </span>
          {otras.map((persona) => {
            const leCabe = cabe(persona, bloque);
            const reparo = persona.libres == null ? "faltan sus horas" : "no le cabe";
            return (
              <Button
                key={persona.user_id}
                size="lg"
                variant={leCabe ? "default" : "outline"}
                className={cn("h-11 max-w-full min-w-0 px-4 max-md:w-full", !leCabe && "bg-transparent")}
                disabled={pasando}
                aria-label={leCabe ? undefined : `${persona.nombre}, ${reparo}. Pasar igualmente`}
                onClick={() => pasarA(persona)}
              >
                <span className="truncate">{persona.nombre}</span>
              </Button>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}
