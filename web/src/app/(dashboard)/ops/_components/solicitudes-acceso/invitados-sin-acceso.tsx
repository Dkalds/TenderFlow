"use client";

/**
 * Invitados a un equipo que no pueden entrar.
 *
 * Una organización puede invitar a cualquiera, pero invitar no da acceso a
 * Outvey: a esa persona el alta la rechaza y quien la invitó no se entera. Solo
 * ocupa sitio cuando hay alguien, o cuando no se ha podido saber.
 */

import { useState } from "react";
import { PanelError, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/utils";
import { type InvitadoSinEntrar, useDarAcceso, useInvitadosSinAcceso } from "../../_hooks/use-solicitudes-acceso";
import { ConfirmarEnFila } from "./confirmar-en-fila";

function procedencia(invitado: InvitadoSinEntrar): string {
  const quien = invitado.invited_by_name ? ` por ${invitado.invited_by_name}` : "";
  return [
    invitado.organization_name,
    `invitado${quien} el ${formatDateTime(invitado.created_at)}`,
    `${invitado.caducada ? "caducó" : "caduca"} el ${formatDateTime(invitado.expires_at)}`,
  ].join(" · ");
}

export function InvitadosSinAcceso() {
  const { data: invitados, error, refetch } = useInvitadosSinAcceso();
  const darAcceso = useDarAcceso();
  const [porConfirmar, setPorConfirmar] = useState<number | null>(null);

  if (!error && !invitados?.length) return null;

  return (
    <div className="border-divider mt-5 border-t pt-4">
      <SectionTitle as="h3" className="mb-0">
        Invitados que no pueden entrar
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
          <p className="text-tf-meta text-muted-foreground mt-1">
            Su equipo los invitó, pero invitar no da acceso a Outvey. Al dárselo entran con esa misma invitación,
            mientras no caduque.
          </p>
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
                </div>
                {invitado.tiene_acceso ? null : porConfirmar === invitado.id ? (
                  <ConfirmarEnFila
                    aviso={`${invitado.email} podrá entrar y recibirá un correo que se lo dice.`}
                    boton="dar acceso"
                    ocupado={darAcceso.isPending}
                    onCancelar={() => setPorConfirmar(null)}
                    onConfirmar={() =>
                      darAcceso.mutate(
                        { kind: "email", value: invitado.email },
                        { onSettled: () => setPorConfirmar(null) },
                      )
                    }
                  />
                ) : (
                  <Button
                    size="sm"
                    disabled={darAcceso.isPending}
                    aria-label={`Dar acceso a ${invitado.email}`}
                    onClick={() => setPorConfirmar(invitado.id)}
                  >
                    Dar acceso
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
