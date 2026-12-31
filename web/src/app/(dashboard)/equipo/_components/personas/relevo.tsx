"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import type { OrganizationMember } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import {
  cuandoCierra,
  loQueLleva,
  nombreCompleto,
  nombreCorto,
  nombreOferta,
  ofertas,
  type OfertaPulso,
  proponerRelevo,
  type Pulso,
  quienPuedeSeguir,
  type Relevo as RelevoDeOferta,
  relevosDe,
} from "../../_lib/personas";

/** Con más gente, las caras de cada oferta no dejarían ver las demás: se elige en una lista. */
const CARAS = 6;

/** Elegir a una persona del equipo por su nombre. */
export function Quien({
  rotulo,
  candidatos,
  elegida,
  onElegir,
}: {
  rotulo: string;
  candidatos: readonly OrganizationMember[];
  elegida: number | undefined;
  onElegir: (userId: number) => void;
}) {
  if (candidatos.length > CARAS)
    return (
      <select
        aria-label={rotulo}
        value={elegida ?? ""}
        onChange={(evento) => onElegir(Number(evento.target.value))}
        className="border-input bg-card text-campo h-10 w-full rounded-md border px-2.5"
      >
        {candidatos.map((otra) => (
          <option key={otra.user_id} value={otra.user_id}>
            {nombreCompleto(otra)}
          </option>
        ))}
      </select>
    );
  return (
    <div role="group" aria-label={rotulo} className="flex flex-wrap gap-1.5">
      {candidatos.map((otra) => (
        <button
          key={otra.user_id}
          type="button"
          aria-pressed={otra.user_id === elegida}
          onClick={() => onElegir(otra.user_id)}
          className={cn(
            "text-tf-body h-10 max-w-full cursor-pointer truncate rounded-md border px-3 transition-colors",
            otra.user_id === elegida
              ? "border-primary bg-primary text-primary-foreground font-semibold"
              : "border-input hover:bg-accent",
          )}
        >
          {nombreCorto(otra)}
        </button>
      ))}
    </div>
  );
}

/** Antes de quitar a alguien: quién sigue con cada oferta suya y con sus tareas. */
export function Relevo({
  persona,
  equipo,
  pulso,
  ocupada,
  onQuitar,
  onCancelar,
}: {
  persona: OrganizationMember;
  equipo: readonly OrganizationMember[];
  /** `null` si no se pudo leer lo que lleva: se quita igual, pero sabiéndolo. */
  pulso: Pulso | null;
  ocupada: boolean;
  onQuitar: (relevos: RelevoDeOferta[]) => void;
  onCancelar: () => void;
}) {
  const candidatos = quienPuedeSeguir(equipo, persona.user_id);
  const [reparto, setReparto] = React.useState<Record<number, number>>({});
  // Lo ya propuesto no cambia solo, que puede estar leído. Una oferta que llegue con esto
  // abierto, o la que iba a alguien que ya no puede, sí estrenan a quién ir.
  const propuesta = pulso ? proponerRelevo(pulso, persona.user_id, candidatos) : {};
  const nuevas = Object.entries(propuesta).filter(
    ([oferta]) => !candidatos.some(({ user_id }) => user_id === reparto[Number(oferta)]),
  );
  if (nuevas.length) setReparto({ ...reparto, ...Object.fromEntries(nuevas) });
  const { suyas, conTareas } = pulso ? loQueLleva(pulso, persona.user_id) : { suyas: [], conTareas: [] };
  const nombre = nombreCorto(persona);
  const nada = suyas.length + conTareas.length === 0;
  const sinNadie = !nada && candidatos.length === 0;

  const fila = (oferta: OfertaPulso) => (
    <li key={oferta.pursuit_id} className="border-divider space-y-2 border-t pt-3">
      <div className="text-tf-body flex justify-between gap-3">
        <span className="min-w-0 truncate font-semibold">{nombreOferta(oferta)}</span>
        <span className="tf-tnum flex-none">{cuandoCierra(oferta)}</span>
      </div>
      <Quien
        rotulo={`Quién sigue con ${nombreOferta(oferta)}`}
        candidatos={candidatos}
        elegida={reparto[oferta.pursuit_id]}
        onElegir={(userId) => setReparto({ ...reparto, [oferta.pursuit_id]: userId })}
      />
    </li>
  );

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <h3 className="font-display text-tf-title font-semibold">
          {nada || sinNadie ? `¿Quitar a ${nombre} del equipo?` : `¿Quién sigue con lo de ${nombre}?`}
        </h3>
        <p className="text-tf-body text-muted-foreground">
          {pulso === null
            ? "No se pudo leer qué ofertas lleva: si tiene alguna, se quedará sin responsable."
            : sinNadie
              ? `Lleva ${ofertas(suyas.length)} y no hay nadie más que pueda llevarlas: se quedarán sin responsable.`
              : nada
                ? "Dejará de ver lo del equipo desde ahora."
                : "Te proponemos a quien lleva menos. Cámbialo si quieres."}
        </p>
      </div>
      {sinNadie ? null : (
        <>
          {suyas.length > 0 ? <ul className="space-y-1.5">{suyas.map(fila)}</ul> : null}
          {conTareas.length > 0 ? (
            <div className="space-y-2">
              <h4 className="text-tf-body font-semibold">Sus tareas en otras ofertas</h4>
              <ul className="space-y-1.5">{conTareas.map(fila)}</ul>
            </div>
          ) : null}
        </>
      )}
      <p className="text-tf-meta text-muted-foreground">
        Sus reglas compartidas y sus conexiones se apagan, y las invitaciones que mandó dejan de valer. Eso no vuelve al
        deshacer.
      </p>
      <div className="flex flex-col gap-2">
        <Button
          variant="destructive"
          className="h-auto min-h-11 w-full py-2 whitespace-normal"
          disabled={ocupada}
          onClick={() => onQuitar(pulso ? relevosDe(pulso, persona.user_id, reparto) : [])}
        >
          {suyas.length && !sinNadie
            ? `Quitar a ${nombre} y pasar ${suyas.length === 1 ? "su oferta" : `sus ${ofertas(suyas.length)}`}`
            : `Quitar a ${nombre}`}
        </Button>
        <Button variant="ghost" className="h-11 w-full" disabled={ocupada} onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
    </div>
  );
}
