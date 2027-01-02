"use client";

/** Lo que pide la ficha blanca de El primer día en cada paso. */
import * as React from "react";
import Link from "next/link";
import { NIF_NO_CUADRA, nifLimpio } from "@/components/onboarding/nif-de-entrada";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useSession } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { useFormCorreos } from "../../_hooks/use-form-correos";
import type { Invitadas } from "../../_hooks/use-invitations";
import type { PrimerDiaEnCurso } from "../../_hooks/use-primer-dia";
import { sumarInvitadas } from "../../_lib/correos";
import { CampoCorreos } from "../personas/campo-correos";
import { ENLACE } from "../personas/ficha-persona";

const ALTO = "h-11 w-full";

export function PasoNif({ dia }: { dia: PrimerDiaEnCurso }) {
  const [texto, setTexto] = React.useState(dia.escrito);
  const [error, setError] = React.useState<string | null>(null);
  const buscar = (evento: React.FormEvent) => {
    evento.preventDefault();
    const nif = nifLimpio(texto);
    setError(nif ? null : NIF_NO_CUADRA);
    if (nif) dia.buscar(nif);
  };
  const fallo = error ?? (dia.noSePudoBuscar ? "No se pudo buscar. Inténtalo otra vez." : null);
  return (
    <form onSubmit={buscar} noValidate className="space-y-3">
      <Field
        label="NIF"
        htmlFor="primer-nif"
        hint="Buscamos en los contratos públicos y en el registro del ENS: lo que has ganado y lo que acreditas."
        error={fallo}
      >
        <Input
          id="primer-nif"
          value={texto}
          onChange={(evento) => {
            setTexto(evento.target.value);
            setError(null);
          }}
          placeholder="B00000000"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          maxLength={20}
          className="font-display text-tf-title h-14 px-4 uppercase"
        />
      </Field>
      <Button type="submit" className={ALTO} disabled={!texto.trim() || dia.buscando}>
        {dia.buscando ? "Buscando…" : "Buscar"}
      </Button>
      <button
        type="button"
        className={cn(ENLACE, "diana-tactil cursor-pointer")}
        disabled={dia.buscando}
        onClick={dia.seguirSinBuscar}
      >
        Seguir solo con el nombre
      </button>
    </form>
  );
}

export function PasoEquipo({ dia, organizationId }: { dia: PrimerDiaEnCurso; organizationId: number }) {
  const { user } = useSession();
  const form = useFormCorreos(organizationId, user ? [user] : []);
  // Si alguna falla se queda aquí, y al acabar se cuentan también las que ya habían salido.
  const [hechas, setHechas] = React.useState<Invitadas>({ entran: [], invitados: [], sinCorreo: [] });
  const enviar = async (evento: React.FormEvent) => {
    evento.preventDefault();
    const envio = await form.enviar("member");
    if (!envio) return;
    const total = sumarInvitadas(hechas, envio.resultado);
    if (envio.quedan) setHechas(total);
    else dia.terminar(total);
  };
  return (
    <form onSubmit={(evento) => void enviar(evento)} noValidate className="space-y-4">
      <CampoCorreos
        {...form.campo}
        id="primer-correos"
        etiqueta="Correos de tu equipo"
        ayuda="Verán las mismas ofertas que tú. Luego puedes cambiar lo que puede hacer cada persona."
      />
      <div className="flex gap-2">
        <Button type="submit" className="h-11 flex-1" disabled={form.enviando || form.vacio}>
          {form.enviando ? "Enviando…" : form.cuantos > 1 ? `Invitar a ${form.cuantos}` : "Invitar"}
        </Button>
        <Button
          type="button"
          variant="outline"
          className="h-11"
          disabled={form.enviando}
          onClick={() => dia.terminar(hechas)}
        >
          Ahora no
        </Button>
      </div>
    </form>
  );
}

/** Con el equipo ya creado, lo que no entró se dice hasta que entre: también en el último paso. */
export const SinGuardar = ({ dia }: { dia: PrimerDiaEnCurso }) => (
  <div role="alert" className="bg-sol/25 text-tf-body space-y-1 rounded-md p-3">
    <p>Tu equipo está creado, pero no se pudo guardar todo lo de tu empresa.</p>
    <button
      type="button"
      className={cn(ENLACE, "diana-tactil cursor-pointer")}
      disabled={dia.trayendo}
      onClick={() => void dia.reintentar()}
    >
      {dia.trayendo ? "Guardando…" : "Intentarlo otra vez"}
    </button>
  </div>
);

const SALIDA =
  "bg-muted hover:bg-accent text-tf-body block w-full cursor-pointer rounded-md px-4 py-3 text-left transition-colors";

export function PasoHecho({
  resultado,
  faltaTraer,
  vende,
  onTecnologias,
  onEmpresa,
  onPersonas,
}: {
  resultado: string;
  /** Con algo sin guardar no se sabe si sus tecnologías entraron: ni se promete ni se pide. */
  faltaTraer: boolean;
  /** Sin tecnologías nada puede encajar: lo primero es elegirlas. */
  vende: boolean;
  onTecnologias: () => void;
  onEmpresa: () => void;
  onPersonas: () => void;
}) {
  return (
    <div className="space-y-3">
      {resultado ? <p className="text-tf-body wrap-anywhere">{resultado}</p> : null}
      <h3 className="font-display text-tf-title font-semibold">¿Por dónde sigues?</h3>
      {faltaTraer ? null : vende ? (
        <Link href="/radar" className={SALIDA}>
          <Salida titulo="Mira las licitaciones que encajan" detalle="Las abiertas de lo que vendes, en el Radar" />
        </Link>
      ) : (
        <button type="button" onClick={onTecnologias} className={SALIDA}>
          <Salida titulo="Elige qué vendes" detalle="Con eso sabemos qué licitaciones te encajan" />
        </button>
      )}
      <button type="button" onClick={onEmpresa} className={SALIDA}>
        <Salida titulo="Completa lo que falta" detalle="Facturación y otros certificados. Los puedes soltar en PDF" />
      </button>
      <button type="button" onClick={onPersonas} className={SALIDA}>
        <Salida titulo="Mira a tu equipo" detalle="Quién está y qué puede hacer" />
      </button>
    </div>
  );
}

const Salida = ({ titulo, detalle }: { titulo: string; detalle: string }) => (
  <>
    <span className="block font-semibold">{titulo}</span> <span className="text-muted-foreground block">{detalle}</span>
  </>
);
