"use client";

/** Lo que pide la ficha blanca de El primer día en cada paso. */
import * as React from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useSession } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { useFormCorreos } from "../../_hooks/use-form-correos";
import type { Invitadas } from "../../_hooks/use-invitations";
import type { PrimerDiaEnCurso } from "../../_hooks/use-primer-dia";
import { sumarInvitadas } from "../../_lib/correos";
import { nifLimpio } from "../../_lib/primer-dia";
import { CampoCorreos } from "../personas/campo-correos";
import { ENLACE } from "../personas/ficha-persona";

const ALTO = "h-11 w-full";

export function PasoNif({ dia }: { dia: PrimerDiaEnCurso }) {
  const [texto, setTexto] = React.useState(dia.escrito);
  const [error, setError] = React.useState<string | null>(null);
  const buscar = (evento: React.FormEvent) => {
    evento.preventDefault();
    const nif = nifLimpio(texto);
    setError(nif ? null : "Ese NIF no cuadra. Revisa que esté entero.");
    if (nif) dia.buscar(nif);
  };
  const fallo = error ?? (dia.noSePudoBuscar ? "No se pudo buscar. Inténtalo otra vez." : null);
  return (
    <form onSubmit={buscar} noValidate className="space-y-3">
      <Field
        label="NIF"
        htmlFor="primer-nif"
        hint="Buscamos en los contratos públicos, donde ya están tu nombre y lo que has ganado."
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
        onClick={dia.sinContratos}
      >
        Aún no hemos ganado ninguno
      </button>
    </form>
  );
}

export function PasoEmpresa({ dia }: { dia: PrimerDiaEnCurso }) {
  const { propuesta } = dia;
  if (!propuesta) return null;
  return (
    <div className="space-y-4">
      <div>
        <h3 className="font-display text-tf-title font-semibold text-balance">{propuesta.empresa}</h3>
        <p className="text-tf-body text-muted-foreground tf-tnum">{propuesta.nif}</p>
      </div>
      <Nombrar
        dia={dia}
        nombre={propuesta.empresa}
        etiqueta="Así se llamará tu equipo"
        si="Sí, es mi empresa"
        no="No es"
      />
    </div>
  );
}

export function PasoNombre({ dia }: { dia: PrimerDiaEnCurso }) {
  return <Nombrar dia={dia} nombre="" etiqueta="Nombre de tu empresa" si="Crear mi equipo" no="Volver" />;
}

/** El nombre se decide aquí: después no se cambia. */
function Nombrar({
  dia,
  nombre: deEntrada,
  etiqueta,
  si,
  no,
}: {
  dia: PrimerDiaEnCurso;
  nombre: string;
  etiqueta: string;
  si: string;
  no: string;
}) {
  const [nombre, setNombre] = React.useState(deEntrada);
  return (
    <form
      className="space-y-4"
      onSubmit={(evento) => {
        evento.preventDefault();
        void dia.empezar(nombre.trim());
      }}
    >
      <Field label={etiqueta} htmlFor="primer-nombre">
        <Input
          id="primer-nombre"
          value={nombre}
          maxLength={200}
          autoComplete="organization"
          className="h-11"
          onChange={(evento) => setNombre(evento.target.value)}
        />
      </Field>
      <div className="flex gap-2">
        <Button type="submit" className="h-11 flex-1" disabled={!nombre.trim() || dia.ocupada}>
          {dia.ocupada ? "Creando tu equipo…" : si}
        </Button>
        <Button type="button" variant="outline" className="h-11" disabled={dia.ocupada} onClick={dia.volver}>
          {no}
        </Button>
      </div>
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
    <div className="space-y-4">
      {dia.faltaTraer ? (
        <div role="alert" className="bg-sol/25 text-tf-body space-y-1 rounded-md p-3">
          <p>Tu equipo está creado, pero no se pudo guardar lo que ha ganado tu empresa.</p>
          <button
            type="button"
            className={cn(ENLACE, "diana-tactil cursor-pointer")}
            disabled={dia.trayendo}
            onClick={() => void dia.reintentar()}
          >
            {dia.trayendo ? "Guardando…" : "Intentarlo otra vez"}
          </button>
        </div>
      ) : null}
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
    </div>
  );
}

export function PasoHecho({
  resultado,
  onEmpresa,
  onPersonas,
}: {
  resultado: string;
  onEmpresa: () => void;
  onPersonas: () => void;
}) {
  return (
    <div className="space-y-3">
      {resultado ? <p className="text-tf-body wrap-anywhere">{resultado}</p> : null}
      <h3 className="font-display text-tf-title font-semibold">¿Por dónde sigues?</h3>
      {[
        { titulo: "Suma tus papeles", detalle: "Puede que llegues a más concursos", ir: onEmpresa },
        { titulo: "Mira a tu equipo", detalle: "Quién está y qué puede hacer", ir: onPersonas },
      ].map(({ titulo, detalle, ir }) => (
        <button
          key={titulo}
          type="button"
          onClick={ir}
          className="bg-muted hover:bg-accent text-tf-body block w-full cursor-pointer rounded-md px-4 py-3 text-left transition-colors"
        >
          <span className="block font-semibold">{titulo}</span>{" "}
          <span className="text-muted-foreground block">{detalle}</span>
        </button>
      ))}
    </div>
  );
}
