"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { OrganizationMember } from "@/hooks/use-organization";
import { formatNumber } from "@/lib/utils";
import type { Actividad } from "../../_hooks/use-actividad";
import { useMoverOferta } from "../../_hooks/use-mover-oferta";
import { nombreCompleto, nombreCorto, type OfertaPulso, type Pulso } from "../../_lib/personas";
import { aQuienPasarla, pasarlaA } from "../../_lib/pulsos";
import { Quien } from "../personas/relevo";

/** Lo que saca a una oferta de la quietud: preguntar a quien la lleva o dejarla en otras manos. */
export function QueHacer({ oferta, pulso, actividad }: { oferta: OfertaPulso; pulso: Pulso; actividad: Actividad }) {
  const { equipo, candidatos, yo } = actividad;
  const { ocupada, preguntar, pasar } = useMoverOferta(oferta, actividad);
  const [modo, setModo] = React.useState<"escribir" | "elegir" | null>(null);
  // Quien ya no está en el equipo no va a contestar.
  const lleva = equipo.find(({ user_id }) => user_id === oferta.responsable_user_id);
  const mia = lleva != null && lleva.user_id === yo;
  const propuesta = aQuienPasarla(pulso, candidatos);
  const aPasar = (persona: OrganizationMember) => pasar(persona, persona.user_id === yo);

  if (modo === "escribir" && lleva)
    return (
      <Mensaje
        rotulo={mia ? "Cuenta cómo va" : `Pregunta a ${nombreCorto(lleva)}`}
        inicial={mia ? "" : `¿Cómo va? Lleva ${formatNumber(oferta.dias_sin_moverse)} días sin moverse.`}
        ocupada={ocupada}
        onCancelar={() => setModo(null)}
        onEnviar={(texto) =>
          mia
            ? preguntar(texto, "Ya lo sabe tu equipo.")
            : // Entre llaves el nombre viaja entero: con dos Anas, «@Ana» no avisaría a ninguna.
              preguntar(
                `@{${nombreCompleto(lleva)}} ${texto}`,
                `Preguntado. Le llega un aviso a ${nombreCorto(lleva)}.`,
              )
        }
      />
    );

  return (
    <div className="mt-3 space-y-2" aria-busy={ocupada || undefined}>
      {!lleva ? (
        <p className="text-muted-foreground">
          {oferta.responsable ? `La llevaba ${oferta.responsable}, que ya no está.` : "No la lleva nadie."}
        </p>
      ) : null}
      {lleva ? (
        <Button className="h-11 w-full" disabled={ocupada} onClick={() => setModo("escribir")}>
          {mia ? "Contar cómo va" : `Preguntar a ${nombreCorto(lleva)}`}
        </Button>
      ) : null}
      {modo === "elegir" ? (
        <div className="space-y-2 pt-1">
          <Quien
            rotulo="Pasar la oferta a"
            candidatos={candidatos}
            elegida={undefined}
            onElegir={(userId) => {
              const persona = candidatos.find(({ user_id }) => user_id === userId);
              if (persona && !ocupada) aPasar(persona);
            }}
          />
          <Button variant="link" className="h-11 px-0 md:h-9" onClick={() => setModo(null)}>
            Cancelar
          </Button>
        </div>
      ) : propuesta ? (
        <>
          <Button
            variant={lleva ? "outline" : "default"}
            className="h-auto min-h-11 w-full whitespace-normal"
            disabled={ocupada}
            onClick={() => aPasar(propuesta)}
          >
            {pasarlaA(pulso, propuesta, yo)}
          </Button>
          {candidatos.length > 1 ? (
            <Button variant="link" className="h-11 px-0 md:h-9" disabled={ocupada} onClick={() => setModo("elegir")}>
              Elegir a otra persona
            </Button>
          ) : null}
        </>
      ) : null}
    </div>
  );
}

function Mensaje({
  rotulo,
  inicial,
  ocupada,
  onEnviar,
  onCancelar,
}: {
  rotulo: string;
  inicial: string;
  ocupada: boolean;
  onEnviar: (texto: string) => void;
  onCancelar: () => void;
}) {
  const id = React.useId();
  const [texto, setTexto] = React.useState(inicial);
  const campo = React.useRef<HTMLTextAreaElement>(null);
  React.useEffect(() => campo.current?.focus(), []);
  const listo = texto.trim();
  return (
    <form
      className="mt-3 space-y-2"
      onSubmit={(evento) => {
        evento.preventDefault();
        if (listo && !ocupada) onEnviar(listo);
      }}
    >
      <label htmlFor={id} className="block font-semibold">
        {rotulo}
      </label>
      <Textarea
        id={id}
        ref={campo}
        rows={3}
        maxLength={500}
        value={texto}
        onChange={({ target }) => setTexto(target.value)}
        className="bg-card"
      />
      <div className="flex gap-2">
        <Button type="submit" className="h-11 flex-1" disabled={!listo || ocupada}>
          {ocupada ? "Enviando…" : "Enviar"}
        </Button>
        <Button type="button" variant="outline" className="h-11" disabled={ocupada} onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
    </form>
  );
}
