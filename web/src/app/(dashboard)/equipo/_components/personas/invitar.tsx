"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import type { OrganizationMember } from "@/hooks/use-organization";
import { useFormCorreos } from "../../_hooks/use-form-correos";
import { contarFallos, contarInvitadas } from "../../_lib/correos";
import type { RolAsignable } from "../../_lib/etiquetas";
import { CampoCorreos } from "./campo-correos";
import { EscaleraRoles } from "./escalera-roles";

/** Invitar a una o a varias personas de golpe, con el mismo rol. */
export function Invitar({
  organizationId,
  equipo,
  posibles,
  onHecho,
  onCancelar,
}: {
  organizationId: number;
  equipo: readonly OrganizationMember[];
  /** Solo quien tiene la propiedad puede invitar administradores. */
  posibles: readonly RolAsignable[];
  /**
   * `aviso`, si algo no salió. Con `quedan`, el formulario sigue abierto con las que no
   * salieron; `undefined` si ya no estaba.
   */
  onHecho: (texto: string, aviso: boolean, quedan: boolean | undefined) => void;
  onCancelar: () => void;
}) {
  const [role, setRole] = React.useState<RolAsignable>("member");
  const campo = React.useRef<HTMLTextAreaElement>(null);
  // Se abre desde un botón lejos de aquí: el foco viene con ella.
  React.useEffect(() => campo.current?.focus(), []);
  const form = useFormCorreos(organizationId, equipo);

  const enviar = async (evento: React.FormEvent) => {
    evento.preventDefault();
    const envio = await form.enviar(role);
    if (!envio) return;
    const contado = contarInvitadas(envio.resultado);
    const { fallos, sinCorreo } = envio.resultado;
    // Si mientras tanto se cerró el formulario, lo que falló ya no está escrito en él.
    const texto = campo.current ? contado : `${contado} ${contarFallos(fallos)}`.trim();
    const aviso = sinCorreo.length > 0 || (!campo.current && fallos.length > 0);
    if (texto) onHecho(texto, aviso, campo.current ? envio.quedan : undefined);
  };

  return (
    <form onSubmit={(evento) => void enviar(evento)} noValidate className="space-y-4">
      <h3 className="font-display text-tf-title font-semibold">Invita a quien falte</h3>
      <CampoCorreos
        {...form.campo}
        ref={campo}
        id="correos-invitar"
        etiqueta="Correos"
        ayuda="Pega varios de golpe. Quien ya tiene cuenta entra en el acto; a los demás les llega un enlace que vale 7 días."
      />
      <div className="space-y-2">
        <h4 className="text-tf-body font-semibold">{form.cuantos > 1 ? "Podrán" : "Podrá"}</h4>
        <EscaleraRoles rol={role} posibles={posibles} onElegir={setRole} sinCima />
      </div>
      <div className="flex gap-2">
        <Button type="submit" className="h-11 flex-1" disabled={form.enviando || form.vacio}>
          {form.enviando ? "Enviando…" : form.cuantos > 1 ? `Enviar ${form.cuantos} invitaciones` : "Enviar invitación"}
        </Button>
        <Button type="button" variant="ghost" className="h-11" disabled={form.enviando} onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
    </form>
  );
}
