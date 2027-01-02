"use client";

import * as React from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import {
  aplazarExpediente,
  type Aviso,
  deshacerAplazamiento,
  destinoDeAviso,
  detalleDeAviso,
  esDeVarias,
  refrescarTriaje,
} from "@/hooks/use-avisos";
import type { useActiveOrganizationId } from "@/hooks/use-organization";
import { registrarEvento } from "@/lib/analytics";
import { reportError } from "@/lib/report-error";
import { toast } from "@/lib/toast";

export const CLASE_FILA =
  "hover:bg-accent hover:text-accent-foreground text-tf-body flex w-full cursor-pointer rounded-md px-2 py-1.5 text-left transition-colors focus-visible:-outline-offset-2";

/** Las acciones pequeñas de la ventana: de cada aviso y «Marcar todo como leído». */
export function Secundaria(props: React.ComponentProps<"button">) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="xs"
      className="text-muted-foreground px-1.5 font-normal max-md:h-8"
      {...props}
    />
  );
}

/** Un aviso en la ventana de la campana, con lo que se puede hacer con él. */
export function FilaAviso({
  aviso,
  organizationId,
  onAbrir,
  onSilenciarRegla,
  onCerrar,
}: {
  aviso: Aviso;
  organizationId: ReturnType<typeof useActiveOrganizationId>;
  onAbrir: (aviso: Aviso) => void;
  onSilenciarRegla: (ruleId: number) => void;
  onCerrar: () => void;
}) {
  const queryClient = useQueryClient();
  const destino = destinoDeAviso(aviso);
  const titulo = aviso.title ?? aviso.type;
  const detalle = detalleDeAviso(aviso);
  // Aplazar es de una licitación: un aviso de varias se decide en el Radar.
  const expediente = esDeVarias(aviso) ? null : aviso.licitacion_id;

  // F5.6 — silenciar y posponer el expediente (`aplazarExpediente`).
  const aplazar = async (idExterno: string, accion: "silenciar" | "posponer", dias: number) => {
    onCerrar();
    try {
      await aplazarExpediente(idExterno, accion, dias, organizationId);
    } catch (err) {
      reportError("NotificationBell.aplazar", err);
      toast.error("No se pudo aplazar el expediente");
      return;
    }
    registrarEvento("radar_triaje", { accion });
    void refrescarTriaje(queryClient);
    toast(accion === "silenciar" ? `Silenciada ${dias} días` : `Te lo recordamos en ${dias} días`, {
      action: {
        label: "Deshacer",
        onClick: () =>
          void deshacerAplazamiento(idExterno, organizationId)
            .then(() => refrescarTriaje(queryClient))
            .catch((err: unknown) => reportError("NotificationBell.deshacer", err)),
      },
    });
  };

  const contenido = (
    <span className="group/aviso flex min-w-0 items-start gap-2" data-leido={aviso.read || undefined}>
      {/* Leído también guarda el hueco: los títulos quedan en la misma vertical. */}
      <span className="bg-primary mt-1.5 size-1.5 shrink-0 rounded-full group-data-leido/aviso:invisible" aria-hidden />
      <span className="min-w-0">
        <span className="block truncate font-medium group-data-leido/aviso:font-normal">{titulo}</span>
        {!aviso.read && <span className="sr-only">{" (sin leer)"}</span>}
        {detalle && <span className="text-tf-micro text-muted-foreground block truncate">{detalle}</span>}
      </span>
    </span>
  );

  return (
    <li className="flex flex-col">
      {destino ? (
        // Abrirlo lo marca como leído, a él solo.
        <Link
          href={destino}
          className={CLASE_FILA}
          onClick={() => {
            onAbrir(aviso);
            onCerrar();
          }}
        >
          {contenido}
        </Link>
      ) : (
        <button
          type="button"
          className={CLASE_FILA}
          aria-label={aviso.read ? titulo : `Marcar como leído: ${titulo}`}
          onClick={() => onAbrir(aviso)}
        >
          {contenido}
        </button>
      )}
      {(expediente || aviso.rule_id != null) && (
        <div className="flex flex-wrap gap-1 pl-5">
          {expediente && (
            <>
              <Secundaria
                aria-label={`Silenciar 30 días: ${titulo}`}
                onClick={() => void aplazar(expediente, "silenciar", 30)}
              >
                Silenciar 30 días
              </Secundaria>
              <Secundaria
                aria-label={`Posponer 7 días: ${titulo}`}
                onClick={() => void aplazar(expediente, "posponer", 7)}
              >
                Posponer 7 días
              </Secundaria>
            </>
          )}
          {aviso.rule_id != null && (
            <Secundaria
              aria-label={`Silenciar esta regla: ${titulo}`}
              onClick={() => {
                onCerrar();
                onSilenciarRegla(aviso.rule_id!);
              }}
            >
              Silenciar esta regla
            </Secundaria>
          )}
        </div>
      )}
    </li>
  );
}
