"use client";

import * as React from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import { PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import type { WebhookDelivery } from "@/hooks/use-webhooks";
import { cn, formatDateTime, formatNumber } from "@/lib/utils";
import { type Llegada, llegadaDe, nombreAviso, RECIENTES } from "../../_lib/conexiones";
import { ENLACE } from "../personas/ficha-persona";

const CASILLA: Record<Llegada, string> = {
  llego: "bg-primary-ramp-3",
  cola: "border-warning border-2 border-dashed",
  no: "bg-sol",
};
const TEXTO: Record<Llegada, string> = { llego: "Llegó", cola: "En cola", no: "No llegó" };

/** Los últimos avisos, uno por casilla, del más antiguo al más reciente; y uno a uno, para quien lo pida. */
export function AvisosRecientes({
  entregas: { data, isPending, error, refetch },
  nombre,
}: {
  entregas: UseQueryResult<WebhookDelivery[]>;
  nombre: string;
}) {
  const [abiertos, setAbiertos] = React.useState(false);
  const lista = React.useId();
  if (isPending) return <Skeleton className="mt-4 h-14 w-full" />;
  if (error)
    return (
      <div className="mt-4">
        <PanelError
          variant="inline"
          title="No se pudo leer qué ha llegado"
          error={error}
          onRetry={() => void refetch()}
        />
      </div>
    );
  if (!data.length) return null;
  const recientes = data.slice(0, RECIENTES);
  const cuantos = (llegada: Llegada) => recientes.filter((entrega) => llegadaDe(entrega) === llegada).length;
  const cola = cuantos("cola");
  return (
    <div className="mt-4">
      <p className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="font-semibold">Los {RECIENTES} últimos avisos</span>{" "}
        <button
          type="button"
          aria-expanded={abiertos}
          aria-controls={abiertos ? lista : undefined}
          onClick={() => setAbiertos(!abiertos)}
          className={cn(ENLACE, "diana-tactil cursor-pointer")}
        >
          {abiertos ? "Ocultar" : "Ver uno a uno"}
        </button>
      </p>
      <div
        role="img"
        aria-label={`Llegaron ${formatNumber(cuantos("llego"))} de ${formatNumber(recientes.length)}${cola ? `; ${formatNumber(cola)} en cola` : ""}`}
        className="mt-2 flex gap-1.5"
      >
        {Array.from({ length: RECIENTES }, (_, i) => recientes[RECIENTES - 1 - i]).map((entrega, i) => (
          <span
            key={entrega?.id ?? `hueco-${i}`}
            className={cn(
              "h-7 max-w-7 flex-1 rounded-sm",
              entrega ? CASILLA[llegadaDe(entrega)] : "border-input border border-dashed",
            )}
          />
        ))}
      </div>
      {abiertos ? (
        <ul id={lista} aria-label={`Últimos avisos a ${nombre}`} className="divide-divider text-tf-meta mt-3 divide-y">
          {recientes.map((entrega) => {
            const llegada = llegadaDe(entrega);
            return (
              <li key={entrega.id} className="flex items-baseline justify-between gap-3 py-2">
                <span className="min-w-0">
                  {nombreAviso(entrega.event_type)}{" "}
                  <span className="text-muted-foreground tf-tnum block">{formatDateTime(entrega.created_at)}</span>
                </span>{" "}
                <span className={cn("flex-none", llegada !== "llego" && "text-warning font-semibold")}>
                  {TEXTO[llegada]}
                  {llegada !== "llego" && entrega.status_code ? ` (${entrega.status_code})` : null}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
