"use client";

import * as React from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { iniciales, statusLabel } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { PURSUIT_STATUSES } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import type { Actividad } from "../../_hooks/use-actividad";
import { cuandoCierra, nombreOferta, type OfertaPulso, type Pulso } from "../../_lib/personas";
import { cuandoFue, hace, queHizo, quienFue } from "../../_lib/pulsos";
import { ENLACE } from "../personas/ficha-persona";
import { QueHacer } from "./que-hacer";

/** Las fases por las que pasa una oferta abierta, en orden. */
const FASES = PURSUIT_STATUSES.slice(0, 5);

/** La oferta elegida: por dónde va, qué se hizo ese día y, si está quieta, qué se puede hacer. */
export function OfertaAbierta({
  actividad,
  pulso,
  oferta,
  ref,
}: {
  actividad: Actividad;
  pulso: Pulso;
  oferta: OfertaPulso;
  ref: React.Ref<HTMLElement>;
}) {
  const { momento, hecho, elegir, puedeMover } = actividad;
  const { pursuit_id: id, organo, titulo, status, momentos = [], quieta, dias_sin_moverse: dias } = oferta;
  const fase = FASES.indexOf(status as (typeof FASES)[number]);
  const cierra = cuandoCierra(oferta);
  const puesto = momento ? momentos.indexOf(momento) : -1;
  const [deshaciendo, empezar] = React.useTransition();
  // El botón pulsado desaparece: el foco pasa a lo que ha pasado y, al deshacer, a la oferta.
  const nombre = React.useRef<HTMLHeadingElement>(null);
  const dicho = React.useRef<HTMLParagraphElement>(null);
  // En el mismo pintado: con `useEffect` la frase sale antes de tener el foco.
  React.useLayoutEffect(() => dicho.current?.focus(), [hecho]);
  return (
    <section ref={ref} aria-label="Oferta elegida" className={cn(SUPERFICIE_PANEL, "text-tf-body p-4 md:p-5.5")}>
      <h3 ref={nombre} tabIndex={-1} className="font-display text-tf-title font-semibold outline-none">
        {nombreOferta(oferta)}
      </h3>
      {organo ? <p className="text-muted-foreground line-clamp-2">{titulo}</p> : null}
      <div aria-hidden="true" className="mt-3.5 flex gap-1">
        {FASES.map((otra, i) => (
          <span key={otra} className={cn("h-2.5 flex-1 rounded-sm", i <= fase ? "bg-primary-ramp-3" : "bg-muted")} />
        ))}
      </div>
      <p className="mt-1.5 flex flex-wrap justify-between gap-x-3">
        <strong className="font-semibold">{statusLabel(status)}</strong>
        <span className="tf-tnum">
          {status === "submitted"
            ? "Esperando el resultado"
            : /^(sin|plazo)/.test(cierra)
              ? cierra.charAt(0).toUpperCase() + cierra.slice(1)
              : `Cierra ${cierra}`}
        </span>
      </p>
      <div className="mt-4 flex items-center gap-3 border-t pt-4">
        {momento ? (
          <>
            <span
              aria-hidden="true"
              className="bg-rail text-rail-foreground grid size-10 flex-none place-items-center rounded-full font-semibold"
            >
              {momento.actor ? iniciales(momento.actor) : "–"}
            </span>
            <p aria-live="polite" className="min-w-0 flex-1 text-pretty">
              <strong className="font-semibold">{quienFue(momento)}</strong>{" "}
              <span className="text-muted-foreground">{cuandoFue(momento)}</span>
              <span className="sr-only">: </span>
              <span className="block">{queHizo(momento)}</span>
            </p>
            {momentos.length > 1 ? (
              <span className="flex flex-none self-start">
                <Paso
                  hacia="Movimiento anterior"
                  destino={momentos[puesto - 1]?.dia}
                  onIr={(dia) => elegir(id, dia)}
                  icono={ChevronLeft}
                />
                <Paso
                  hacia="Movimiento siguiente"
                  destino={momentos[puesto + 1]?.dia}
                  onIr={(dia) => elegir(id, dia)}
                  icono={ChevronRight}
                />
              </span>
            ) : null}
          </>
        ) : (
          <p>Lo último se hizo {hace(dias)}.</p>
        )}
      </div>
      <div role="status">
        {hecho ? (
          <p
            ref={dicho}
            tabIndex={-1}
            className="bg-accent text-accent-foreground mt-4 flex items-center gap-4 rounded-md px-3.5 py-3 font-medium outline-none"
          >
            <span className="min-w-0 flex-1 text-pretty">{hecho.texto}</span>
            {hecho.deshacer ? (
              <button
                type="button"
                disabled={deshaciendo}
                // El fallo lo avisa el global de mutaciones; lo hecho sigue a la vista.
                onClick={() =>
                  empezar(
                    async () =>
                      void (await hecho.deshacer?.().then(
                        () => nombre.current?.focus(),
                        () => undefined,
                      )),
                  )
                }
                className="diana-tactil flex-none cursor-pointer font-semibold underline underline-offset-4 hover:decoration-2 disabled:opacity-50"
              >
                Deshacer
              </button>
            ) : null}
          </p>
        ) : null}
      </div>
      {quieta && !hecho ? (
        <>
          <p className="bg-sol/25 mt-4 rounded-md px-3.5 py-3 font-medium">
            {momento ? "Desde entonces, nada." : null} ¿Sigue viva?
          </p>
          {puedeMover ? <QueHacer key={id} oferta={oferta} pulso={pulso} actividad={actividad} /> : null}
        </>
      ) : null}
      <p className="mt-4">
        <Link href={`/oportunidades/${id}`} className={cn(ENLACE, "diana-tactil")}>
          Abrir la oferta
        </Link>
      </p>
    </section>
  );
}

function Paso({
  hacia,
  destino,
  onIr,
  icono: Icono,
}: {
  hacia: string;
  /** `undefined` en los extremos: el botón se queda, apagado, para no mover el otro. */
  destino: number | undefined;
  onIr: (dia: number) => void;
  icono: typeof ChevronLeft;
}) {
  return (
    <Button
      variant="ghost"
      size="icon"
      className="max-md:size-11"
      aria-label={hacia}
      disabled={destino === undefined}
      onClick={() => destino !== undefined && onIr(destino)}
    >
      <Icono aria-hidden="true" />
    </Button>
  );
}
