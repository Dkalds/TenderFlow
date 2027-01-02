"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { TriangleAlert } from "lucide-react";
import { SUPERFICIE_PANEL } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import type { Organization } from "@/hooks/use-organization";
import { cn } from "@/lib/utils";
import type { Personas } from "../../_hooks/use-personas";
import { nombreCorto } from "../../_lib/personas";
import { Confirmar } from "../conexiones/confirmar";
import { FichaInvitacion } from "./ficha-invitacion";
import { FichaPersona } from "./ficha-persona";

const cargando = () => <Skeleton className="h-72 w-full rounded-md" />;
const Relevo = dynamic(() => import("./relevo").then((modulo) => modulo.Relevo), { loading: cargando });
const Invitar = dynamic(() => import("./invitar").then((modulo) => modulo.Invitar), { loading: cargando });

/** La tarjeta de al lado de la isla: la persona o la invitación elegida, el alta o el relevo. */
export function Ficha({
  organizacion,
  canManage,
  personas,
  ref,
}: {
  organizacion: Organization;
  canManage: boolean;
  personas: Personas;
  ref: React.RefObject<HTMLElement | null>;
}) {
  const { modo, setModo, invitacion, persona, seVa, pulso, equipo, ocupada } = personas;
  const { dicho, pregunta } = modo;
  // El botón que se pulsó se va con lo que enseñaba: el foco se queda en la ficha.
  const anterior = React.useRef(modo);
  React.useEffect(() => {
    if (anterior.current === modo) return;
    anterior.current = modo;
    if (document.activeElement === document.body) ref.current?.focus({ preventScroll: true });
  }, [modo, ref]);
  return (
    <section
      ref={ref}
      tabIndex={-1}
      aria-label={modo.invitar ? "Invitar" : seVa ? `Quitar a ${nombreCorto(seVa)}` : "Persona elegida"}
      className={cn(SUPERFICIE_PANEL, "p-4 outline-none md:p-5.5")}
    >
      <div role="status">
        {dicho ? (
          <p
            className={cn(
              "text-tf-body mb-5 flex items-center gap-4 rounded-md px-3.5 py-3 font-medium",
              dicho.aviso ? "border-warning/30 bg-warning/5 border" : "bg-accent text-accent-foreground",
            )}
          >
            {dicho.aviso ? (
              <TriangleAlert className="text-warning size-4 flex-none self-start" aria-hidden="true" />
            ) : null}
            <span className="min-w-0 flex-1 text-pretty">{dicho.texto}</span>
            {dicho.deshacer ? (
              <button
                type="button"
                disabled={ocupada}
                onClick={dicho.deshacer}
                className="diana-tactil flex-none cursor-pointer font-semibold underline underline-offset-4 hover:decoration-2 disabled:opacity-50"
              >
                Deshacer
              </button>
            ) : null}
          </p>
        ) : null}
      </div>
      {pregunta ? (
        <div className="bg-accent text-accent-foreground text-tf-body mb-5 flow-root rounded-md px-3.5 pb-3.5">
          <Confirmar
            pregunta={pregunta.texto}
            boton="Cambiar"
            peligro={false}
            ocupado={ocupada}
            onSi={pregunta.si}
            onCancelar={() => setModo({})}
          />
        </div>
      ) : null}
      {!personas.miembros.data || (seVa && pulso.isPending) ? (
        cargando()
      ) : modo.invitar ? (
        <Invitar
          organizationId={organizacion.id}
          equipo={equipo}
          posibles={organizacion.role === "owner" ? ["viewer", "member", "admin"] : ["viewer", "member"]}
          onHecho={personas.decir}
          onCancelar={() => setModo({})}
        />
      ) : seVa ? (
        <Relevo
          key={seVa.user_id}
          persona={seVa}
          equipo={equipo}
          pulso={pulso.data ?? null}
          ocupada={ocupada}
          onQuitar={(relevos) => void personas.quitar(seVa, relevos)}
          onCancelar={() => setModo({})}
        />
      ) : invitacion ? (
        <FichaInvitacion
          key={invitacion.id}
          invitacion={invitacion}
          // A un administrador solo lo invita, también otra vez, quien tiene la propiedad.
          puedeReenviar={organizacion.role === "owner" || invitacion.role !== "admin"}
          onHecho={(texto, aviso, nueva) => {
            if (nueva) personas.renovar(invitacion.id, nueva);
            personas.decir(texto, aviso);
          }}
        />
      ) : persona ? (
        <FichaPersona
          persona={persona}
          soyYo={persona.user_id === personas.yo}
          pulso={pulso.isError ? null : pulso.data}
          roles={personas.rolesDe(persona)}
          puedeQuitar={personas.sePuedeQuitar(persona)}
          verCarga={canManage && !organizacion.is_personal}
          ocupada={ocupada}
          onRol={(rol) => personas.cambiarRol(persona, rol)}
          onQuitar={() => setModo({ quitar: persona.user_id })}
        />
      ) : null}
    </section>
  );
}
