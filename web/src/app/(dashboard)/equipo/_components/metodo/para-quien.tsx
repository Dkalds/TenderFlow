"use client";

import * as React from "react";
import { X } from "lucide-react";
import { PanelError } from "@/components/console/panel";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import type { OrganizationMember } from "@/hooks/use-organization";
import type { GuardarProgramacion } from "@/hooks/use-report-schedule";
import { cn } from "@/lib/utils";
import type { Metodo } from "../../_hooks/use-metodo";
import { correosDe } from "../../_lib/correos";
import { nombreCompleto, nombreCorto } from "../../_lib/personas";
import { ENLACE } from "../personas/ficha-persona";

/** Tope de la lista explícita, el de `ReportSchedule.destinatarios` en la API. */
const MAX_DESTINATARIOS = 25;

const mismo = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

/** A quién le llega el resumen: se marca a las personas del equipo y se añaden correos de fuera. */
export function ParaQuien({ metodo, programacion }: { metodo: Metodo; programacion: GuardarProgramacion }) {
  const { miembros } = metodo;
  return (
    <div className="space-y-3">
      <p className="font-semibold">Para quién</p>
      {miembros.data ? (
        <Elegir metodo={metodo} programacion={programacion} />
      ) : miembros.isError ? (
        // Sin saber quién administra, añadir un correo los dejaría a ellos fuera de la lista.
        <PanelError
          variant="inline"
          title="No se pudo leer quién está en el equipo"
          error={miembros.error}
          onRetry={() => void miembros.refetch()}
        />
      ) : (
        <Skeleton className="h-18 w-full max-w-sm" />
      )}
    </div>
  );
}

function Elegir({ metodo: { equipo, resumen }, programacion }: { metodo: Metodo; programacion: GuardarProgramacion }) {
  const conCorreo = equipo.filter((persona): persona is OrganizationMember & { email: string } => !!persona.email);
  const deSerie = conCorreo.filter(({ role }) => role === "owner" || role === "admin").map(({ email }) => email);
  // Sin lista propia le llega a quien administre el equipo el día de cada envío.
  const lista = programacion.destinatarios ?? deSerie;
  const deFuera = lista.filter((correo) => !conCorreo.some(({ email }) => mismo(email, correo)));
  const cambiar = (destinatarios: string[] | null) => resumen.cambiar({ ...programacion, destinatarios });
  const quitar = (correo: string) => cambiar(lista.filter((otro) => !mismo(otro, correo)));
  const lleno = lista.length >= MAX_DESTINATARIOS;
  return (
    <>
      <div role="group" aria-label="Quién lo recibe" className="flex flex-wrap gap-x-4 gap-y-3">
        {conCorreo.map((persona) => {
          const recibe = lista.some((correo) => mismo(correo, persona.email));
          return (
            <button
              key={persona.user_id}
              type="button"
              aria-pressed={recibe}
              aria-label={nombreCompleto(persona)}
              disabled={!recibe && lleno}
              onClick={() => (recibe ? quitar(persona.email) : cambiar([...lista, persona.email]))}
              className="group text-tf-meta flex min-w-12 cursor-pointer flex-col items-center gap-1 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span
                aria-hidden="true"
                data-iniciales={iniciales(nombreCompleto(persona))}
                className={cn(
                  "text-tf-body grid size-12 place-items-center rounded-full border-2 font-semibold transition-colors before:content-[attr(data-iniciales)]",
                  recibe
                    ? "bg-primary border-primary text-primary-foreground"
                    : "border-muted-foreground text-muted-foreground group-hover:bg-muted border-dashed",
                )}
              />
              <span className={recibe ? "font-semibold" : "text-muted-foreground"}>{nombreCorto(persona)}</span>
            </button>
          );
        })}
      </div>
      {deFuera.length ? (
        <ul className="flex flex-wrap gap-2">
          {deFuera.map((correo) => (
            <li
              key={correo}
              className="bg-card text-tf-body flex max-w-full items-center gap-1 rounded-md border pl-3 max-md:min-h-11"
            >
              <span className="truncate">{correo}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-11 md:size-8"
                aria-label={`Quitar ${correo}`}
                onClick={() => quitar(correo)}
              >
                <X aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      <CorreoDeFuera
        lleno={lleno}
        onAnadir={(correos) =>
          cambiar(
            [...lista, ...correos.filter((correo) => !lista.some((otro) => mismo(otro, correo)))].slice(
              0,
              MAX_DESTINATARIOS,
            ),
          )
        }
      />
      {programacion.destinatarios ? (
        <button type="button" className={cn(ENLACE, "diana-tactil cursor-pointer")} onClick={() => cambiar(null)}>
          Volver a quienes administran el equipo
        </button>
      ) : null}
    </>
  );
}

function CorreoDeFuera({ lleno, onAnadir }: { lleno: boolean; onAnadir: (correos: string[]) => void }) {
  const [abierto, setAbierto] = React.useState(false);
  const [texto, setTexto] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const campo = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => {
    if (abierto) campo.current?.focus();
  }, [abierto]);
  if (lleno) {
    return <p className="text-tf-body text-muted-foreground">Caben {MAX_DESTINATARIOS}, y ya están todos.</p>;
  }
  if (!abierto) {
    return (
      <button
        type="button"
        className={cn(ENLACE, "diana-tactil block cursor-pointer")}
        onClick={() => setAbierto(true)}
      >
        Añadir un correo de fuera
      </button>
    );
  }
  const anadir = (evento: React.FormEvent) => {
    evento.preventDefault();
    const { correos, malEscritos } = correosDe(texto);
    if (malEscritos.length || !correos.length) {
      setError(malEscritos.length ? `Revisa ${malEscritos.join(", ")}.` : "Escribe un correo completo.");
      return;
    }
    onAnadir(correos);
    setTexto("");
    setError(null);
    setAbierto(false);
  };
  return (
    <form onSubmit={anadir} noValidate className="flex max-w-lg items-start gap-2">
      <div className="min-w-0 flex-1">
        <Field label="Correo de fuera" htmlFor="informe-correo" hint="No hace falta que tenga cuenta." error={error}>
          <Input
            ref={campo}
            id="informe-correo"
            type="email"
            autoComplete="off"
            value={texto}
            onChange={({ target }) => setTexto(target.value)}
            className="max-md:h-11"
          />
        </Field>
      </div>
      <Button type="submit" variant="outline" className="mt-6 max-md:h-11">
        Añadir
      </Button>
    </form>
  );
}
