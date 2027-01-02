"use client";

/**
 * La oferta elegida y a quién pasársela. Pasar una oferta es cambiar su
 * responsable y el de las tareas que le quedan a esa persona en estas semanas. Si
 * la lleva otra, solo pasan las tareas: nadie se la ha quitado.
 */
import * as React from "react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { useActualizarTarea } from "@/hooks/use-pursuit-tasks";
import { useMoverPursuit } from "@/hooks/use-pursuits";
import { toast } from "@/lib/toast";
import { cn, formatNumber } from "@/lib/utils";
import { cabe, cierra, horas, nombreOferta, type Bloque, type Columna, type Persona } from "../../_lib/equipo";

/** Un cambio. Sin `destino`, vuelve a quien lo tenía; a quien ya no está en el equipo no se puede. */
type Paso = (destino?: number) => Promise<unknown>;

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
  const mover = useMoverPursuit({ errorTitle: "No se pudo pasar la oferta" });
  const [pasando, pasar] = React.useTransition();
  const titular = React.useRef<HTMLHeadingElement>(null);
  const otras = personas.filter(({ user_id }) => user_id !== columna.user_id);
  const { ofertas } = bloque;
  const unica = ofertas.length === 1 ? ofertas[0] : null;
  const nombre = unica ? nombreOferta(unica) : `${formatNumber(ofertas.length)} ofertas pequeñas`;
  // A quien la lleva sin tener estas tareas no se le quita.
  const deOtra = ({ responsable_user_id: lleva }: Bloque["ofertas"][number]) =>
    lleva != null && lleva !== columna.user_id;
  const lleva = unica && deOtra(unica) ? personas.find((p) => p.user_id === unica.responsable_user_id) : undefined;
  const ajenas = ofertas.filter(deOtra).length;
  const deQuien = columna.user_id == null ? "no son de nadie" : `son de ${columna.nombre}`;

  const pasosDeTareas = ({ pursuit_id: pursuitId, tareas }: Bloque["ofertas"][number]) =>
    tareas.map<Paso>(
      (taskId) =>
        (destino = columna.user_id ?? undefined) =>
          actualizar.mutateAsync({
            pursuitId,
            taskId,
            ...(destino == null ? { limpiar_responsable: true } : { responsable_user_id: destino }),
          }),
    );
  const pasoDeResponsable = ({
    pursuit_id: id,
    responsable_user_id: antes = null,
    version,
  }: Bloque["ofertas"][number]): Paso => {
    let actual = version;
    return async (destino) => {
      // Con la versión no se pisa a quien la haya movido mientras tanto, tampoco al deshacer.
      const cambio = { responsible_user_id: destino ?? antes, expected_version: actual };
      ({ version: actual } = await mover.mutateAsync({ id, ...cambio }));
    };
  };
  /** Si una cosa no se puede devolver, sigue con las demás. */
  const devolver = async (pasos: Paso[]) => {
    for (const paso of pasos) await paso().catch(() => undefined);
    // Un fallo no vuelve a pedir el reparto, y con la versión vieja fallaría siempre.
    await mover.invalidar();
  };
  const pasarA = (persona: Persona) =>
    pasar(async () => {
      // shortcut: una petición por cambio, y un corte de red a mitad puede dejarla repartida; si llega a pasar, un
      // endpoint que la pase de una vez. El responsable va al final: cambiarlo avisa a esa persona, y devolverlo, a la otra.
      const pasos = [...ofertas.flatMap(pasosDeTareas), ...ofertas.filter((o) => !deOtra(o)).map(pasoDeResponsable)];
      let hechos = 0;
      try {
        for (const paso of pasos) {
          await paso(persona.user_id);
          hechos += 1;
        }
      } catch {
        // El fallo lo avisa el global de mutaciones. O pasa entera o se queda como estaba.
        await devolver(pasos.slice(0, hechos));
        return;
      }
      onPasada(persona.user_id);
      // El botón pulsado desaparece: ya la lleva esa persona.
      titular.current?.focus({ preventScroll: true });
      const hecho =
        ajenas === 0
          ? `ahora ${unica ? "la" : "las"} lleva`
          : ajenas === ofertas.length
            ? "sus tareas pasan a"
            : "pasan a";
      toast.success(`${nombre}: ${hecho} ${persona.nombre}`, {
        action: { label: "Deshacer", onClick: () => void devolver(pasos) },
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
          {lleva
            ? `La lleva ${lleva.nombre}; estas tareas ${deQuien}.`
            : ajenas > 0
              ? `Sus tareas ${deQuien}.`
              : columna.user_id == null
                ? `No ${unica ? "la" : "las"} lleva nadie.`
                : `${unica ? "La" : "Las"} lleva ${columna.nombre}.`}{" "}
          {unica ? "Cierra" : "La primera cierra"} {cierra(bloque.dias)}.
        </p>
        <p className="text-tf-body flex flex-wrap gap-x-4">
          {ofertas.map((oferta) => (
            <Link
              key={oferta.pursuit_id}
              href={`/oportunidades/${oferta.pursuit_id}#tareas-oferta`}
              className="max-w-full truncate underline underline-offset-2 hover:decoration-2 pointer-coarse:py-2.5"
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
