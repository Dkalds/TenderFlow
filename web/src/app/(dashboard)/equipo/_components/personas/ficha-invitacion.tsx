"use client";

import { Button } from "@/components/ui/button";
import { type OrganizationInvitation, useResendInvitation, useRevokeInvitation } from "../../_hooks/use-invitations";
import { deCorreo, esperaDe, inicial } from "../../_lib/personas";
import { EscaleraRoles } from "./escalera-roles";
import { CabeceraFicha } from "./ficha-persona";

/** Quien tiene el enlace y aún no ha entrado. */
export function FichaInvitacion({
  invitacion,
  puedeReenviar,
  onHecho,
}: {
  invitacion: OrganizationInvitation;
  puedeReenviar: boolean;
  /** `aviso`, si algo no salió; `nueva` es la invitación que sustituye a esta. */
  onHecho: (texto: string, aviso: boolean, nueva?: number) => void;
}) {
  const reenviar = useResendInvitation(invitacion.organization_id);
  const retirar = useRevokeInvitation(invitacion.organization_id);
  const ocupada = reenviar.isPending || retirar.isPending;
  const { texto } = esperaDe(invitacion);
  return (
    <div className="space-y-5">
      <CabeceraFicha
        espera
        letra={inicial(deCorreo(invitacion))}
        nombre={deCorreo(invitacion)}
        detalle={invitacion.email}
      />
      <p className="text-tf-body font-semibold">
        {texto.startsWith("quedan") ? `Al enlace le ${texto}.` : `El enlace ${texto}.`}
      </p>
      <div className="space-y-2">
        <h4 className="text-tf-body text-muted-foreground">Cuando entre, podrá</h4>
        <EscaleraRoles rol={invitacion.role} posibles={[]} onElegir={() => {}} sinCima />
      </div>
      <div className="flex gap-2">
        {puedeReenviar ? (
          <Button
            className="h-11 flex-1"
            disabled={ocupada}
            // El fallo lo avisa el global de mutaciones. Con `mutate`, el aviso se
            // perdería al cerrarse esta ficha.
            onClick={() =>
              void reenviar.mutateAsync(invitacion.id).then(
                ({ id, email_sent }) =>
                  onHecho(
                    email_sent === false
                      ? `El correo a ${invitacion.email} no salió, y el enlace que tenía ya no vale. Comprueba la dirección: si está bien, prueba más tarde; si sigue sin salir, invita a esa persona con otro correo.`
                      : `Enviada otra vez a ${invitacion.email}. El enlace vale 7 días.`,
                    email_sent === false,
                    id,
                  ),
                () => {},
              )
            }
          >
            {reenviar.isPending ? "Reenviando…" : "Reenviar"}
          </Button>
        ) : null}
        <Button
          variant="outline"
          className="h-11 flex-1"
          disabled={ocupada}
          onClick={() =>
            void retirar.mutateAsync(invitacion.id).then(
              () => onHecho(`El enlace de ${invitacion.email} ya no vale.`, false),
              () => {},
            )
          }
        >
          {retirar.isPending ? "Retirando…" : "Retirar"}
        </Button>
      </div>
    </div>
  );
}
