"use client";

/**
 * Invitados que no pueden entrar en el equipo que los invitó.
 *
 * Al invitar, la regla del correo corporativo da el acceso sola; quien no la pasa
 * espera aquí, porque el alta lo rechaza y quien lo invitó no se entera. Están
 * también aquellos cuya invitación caducó, tengan o no el acceso. Solo ocupa
 * sitio cuando hay alguien, o cuando no se ha podido saber.
 */

import { useState } from "react";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/utils";
import { type InvitadoSinEntrar, useDarAcceso, useInvitadosSinAcceso } from "../../_hooks/use-solicitudes-acceso";
import { ConfirmarEnFila } from "./confirmar-en-fila";

const DECISION_PREVIA: Record<NonNullable<InvitadoSinEntrar["decision_previa"]>, string> = {
  acceso_retirado: "Ya tuvo acceso y se le retiró.",
  cuenta_desactivada: "Su cuenta está desactivada: reactívala antes en «Usuarios».",
};

function procedencia(invitado: InvitadoSinEntrar): string {
  const quien = invitado.invited_by_name ? ` por ${invitado.invited_by_name}` : "";
  return [
    invitado.organization_name,
    `invitado${quien} el ${formatDateTime(invitado.created_at)}`,
    `${invitado.caducada ? "caducó" : "caduca"} el ${formatDateTime(invitado.expires_at)}`,
  ].join(" · ");
}

/** El botón de la fila y su confirmación. A quien se le retiró el acceso no se le da: se le devuelve. */
function DarAccesoAInvitado({ email, retirado }: { email: string; retirado: boolean }) {
  const darAcceso = useDarAcceso();
  const [porConfirmar, setPorConfirmar] = useState(false);

  if (!porConfirmar) {
    return (
      <Button
        size="sm"
        aria-label={retirado ? `Volver a conceder acceso a ${email}` : `Dar acceso a ${email}`}
        onClick={() => setPorConfirmar(true)}
      >
        {retirado ? "Volver a conceder" : "Dar acceso"}
      </Button>
    );
  }
  return (
    <ConfirmarEnFila
      aviso={`${email} podrá entrar${retirado ? " otra vez" : ""} y recibirá un correo que se lo dice.`}
      boton={retirado ? "volver a conceder" : "dar acceso"}
      ocupado={darAcceso.isPending}
      onCancelar={() => setPorConfirmar(false)}
      onConfirmar={() =>
        darAcceso.mutate(
          { kind: "email", value: email, ...(retirado && { volver_a_conceder: true }) },
          { onSettled: () => setPorConfirmar(false) },
        )
      }
    />
  );
}

export function InvitadosSinAcceso() {
  const { data: invitados, error, refetch } = useInvitadosSinAcceso();

  if (!error && !invitados?.length) return null;

  return (
    <div className="border-divider mt-5 border-t pt-4">
      <SectionTitle as="h3" className="mb-0">
        Invitados que no pueden entrar en su equipo
      </SectionTitle>
      {error ? (
        <PanelError
          variant="inline"
          className="mt-2"
          title="No se pudo saber si hay invitados sin acceso"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : (
        <>
          {invitados?.some((invitado) => !invitado.tiene_acceso) && (
            <p className="text-tf-meta text-muted-foreground mt-1">
              Con un correo de empresa, el acceso se da solo al invitar. Aquí esperan los demás: un correo personal, un
              dominio que no se pudo comprobar, alguien a quien ya se le negó o lo que pasó del tope del día. Si se lo
              das tú, entran con esa misma invitación, mientras no caduque.
            </p>
          )}
          <ul className="divide-divider mt-2 divide-y">
            {invitados?.map((invitado) => (
              <li key={invitado.id} className="flex flex-wrap items-center justify-between gap-3 py-2">
                <div className="min-w-0">
                  <span className="text-tf-body font-medium">{invitado.email}</span>
                  {invitado.caducada && (
                    <Badge variant="outline" size="sm" className="ml-2">
                      Caducada
                    </Badge>
                  )}
                  <p className="text-tf-meta text-muted-foreground mt-0.5">{procedencia(invitado)}</p>
                  {invitado.caducada && (
                    <p className="text-tf-meta text-muted-foreground mt-0.5">
                      {invitado.tiene_acceso ? "Ya tiene acceso: solo falta" : "Además del acceso, hace falta"} que su
                      equipo le reenvíe la invitación.
                    </p>
                  )}
                  {!invitado.tiene_acceso && invitado.decision_previa && (
                    <p className="text-tf-meta mt-0.5">{DECISION_PREVIA[invitado.decision_previa]}</p>
                  )}
                </div>
                {invitado.tiene_acceso || invitado.decision_previa === "cuenta_desactivada" ? null : (
                  <DarAccesoAInvitado
                    email={invitado.email}
                    retirado={invitado.decision_previa === "acceso_retirado"}
                  />
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
