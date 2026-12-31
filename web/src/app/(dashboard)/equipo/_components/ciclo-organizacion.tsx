"use client";

/**
 * Salir, traspasar o borrar la organización (CU-26). Cada rol ve solo lo que
 * puede hacer —la API lo vuelve a comprobar—: un miembro o un administrador
 * sale; quien tiene la propiedad no puede salir sin más (la organización se
 * quedaría sin nadie al mando), así que se le ofrece traspasarla o borrarla.
 * La organización personal no tiene nada de esto: es el sitio por defecto de la
 * cuenta.
 */

import * as React from "react";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { type Organization, type OrganizationMember, useOrganizationMembers } from "@/hooks/use-organization";
import { useSession } from "@/lib/auth";
import { BorrarDialog, SalirDialog, TraspasarDialog } from "./ciclo-organizacion-dialogos";

const TEXTO = "text-tf-body text-muted-foreground max-w-prose";
const BOTON = "h-11 max-w-full px-4 md:h-9";

function etiquetaDe(miembro: OrganizationMember): string {
  const nombre = miembro.display_name;
  if (nombre && miembro.email) return `${nombre} · ${miembro.email}`;
  return nombre ?? miembro.email ?? `Usuario ${miembro.user_id}`;
}

function Salir({ organizacion }: { organizacion: Organization }) {
  const [abierto, setAbierto] = React.useState(false);
  return (
    <>
      <p className={TEXTO}>
        Si sales, dejarás de ver sus oportunidades, cuentas y actividad. Lo que hayas escrito sigue firmado con tu
        nombre.
      </p>
      <Button variant="outline" className={BOTON} onClick={() => setAbierto(true)}>
        <span className="truncate">Salir de {organizacion.name}…</span>
      </Button>
      <SalirDialog organizacion={organizacion} open={abierto} onOpenChange={setAbierto} />
    </>
  );
}

function ElegirDestino({ organizacion }: { organizacion: Organization }) {
  const { user } = useSession();
  // El fallo se pinta aquí con PanelError: sin toast además.
  const miembros = useOrganizationMembers(organizacion.id, { errorEnLinea: true });
  const [elegido, setElegido] = React.useState("");
  const [abierto, setAbierto] = React.useState(false);
  const id = React.useId();
  // Solo miembros activos y que no sean quien mira: la API rechaza el resto.
  const candidatos = (miembros.data ?? []).filter(
    (miembro) => miembro.status === "active" && miembro.user_id !== user?.user_id,
  );
  const destino = candidatos.find((miembro) => String(miembro.user_id) === elegido);

  if (miembros.isLoading) return <Skeleton className="h-9 w-72 rounded-md" />;
  if (miembros.error)
    return (
      <PanelError
        variant="inline"
        title="No se pudieron cargar los miembros"
        error={miembros.error}
        onRetry={() => void miembros.refetch()}
      />
    );
  if (candidatos.length === 0)
    return (
      <PanelEmpty
        size="linea"
        title="Todavía no hay a quién traspasarla"
        hint="Invita antes a otra persona y espera a que entre."
      />
    );
  return (
    <div className="flex flex-wrap items-end gap-2">
      <Field label="Nuevo propietario" htmlFor={`${id}-destino`} className="max-w-full">
        <select
          id={`${id}-destino`}
          value={elegido}
          onChange={(evento) => setElegido(evento.target.value)}
          className="border-input bg-card text-campo h-11 w-72 max-w-full rounded-md border px-2 md:h-9"
        >
          <option value="">Elige a alguien</option>
          {candidatos.map((miembro) => (
            <option key={miembro.user_id} value={String(miembro.user_id)}>
              {etiquetaDe(miembro)}
            </option>
          ))}
        </select>
      </Field>
      <Button variant="outline" className={BOTON} disabled={!destino} onClick={() => setAbierto(true)}>
        Traspasar…
      </Button>
      {destino && (
        <TraspasarDialog organizacion={organizacion} destino={destino} open={abierto} onOpenChange={setAbierto} />
      )}
    </div>
  );
}

function TraspasarOBorrar({ organizacion }: { organizacion: Organization }) {
  const [traspasando, setTraspasando] = React.useState(false);
  const [borrando, setBorrando] = React.useState(false);
  return (
    <>
      <p className={TEXTO}>Es tuya: traspasa la propiedad antes de salir, o bórrala.</p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="outline"
          className={BOTON}
          aria-expanded={traspasando}
          onClick={() => setTraspasando(!traspasando)}
        >
          Traspasar la propiedad
        </Button>
        <Button variant="outline" className={`${BOTON} text-destructive`} onClick={() => setBorrando(true)}>
          Borrar la organización…
        </Button>
      </div>
      {traspasando ? <ElegirDestino organizacion={organizacion} /> : null}
      <BorrarDialog organizacion={organizacion} open={borrando} onOpenChange={setBorrando} />
    </>
  );
}

export function CicloOrganizacion({ organizacion }: { organizacion: Organization }) {
  if (organizacion.is_personal) return null;
  return organizacion.role === "owner" ? (
    <TraspasarOBorrar organizacion={organizacion} />
  ) : (
    <Salir organizacion={organizacion} />
  );
}
