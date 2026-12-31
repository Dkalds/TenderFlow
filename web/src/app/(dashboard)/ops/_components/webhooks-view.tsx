"use client";

/**
 * Sección de Ops › Accesos y claves: todos los webhooks de la instancia, en lectura.
 *
 * No permite crear ni editar a propósito. Un webhook pertenece a una organización, y esa
 * decisión se toma dentro del equipo (Equipo › Conexiones), no desde una consola que ve
 * todas las organizaciones a la vez. Lo que esta sección resuelve es lo que ninguna otra
 * puede: ver las integraciones **sin dueño** heredadas de antes de `v108` y el estado de
 * entrega de todo el conjunto.
 *
 * Sin guarda propia: la pone `administracion-view.tsx`, que es quien la monta.
 */

import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Skeleton } from "@/components/ui/skeleton";
import { useWebhooksGlobales } from "../_hooks/use-webhooks-ambito";
import { WebhookRow } from "./webhooks/webhook-row";

export function WebhooksGlobales() {
  const { data, isPending, error, refetch } = useWebhooksGlobales();

  return (
    <section id="webhooks" aria-labelledby="ops-webhooks" className="space-y-3">
      <div>
        <h2 id="ops-webhooks" className="text-tf-body font-semibold">
          Webhooks
        </h2>
        <p className="text-muted-foreground text-tf-meta mt-1 max-w-prose">
          Todos los de la instancia, en solo lectura. Cada equipo gestiona los suyos desde{" "}
          <strong className="text-foreground font-medium">Equipo › Conexiones</strong>; aquí aparecen además los que no
          tienen organización, heredados de antes de que los webhooks tuvieran dueño.
        </p>
      </div>

      {error != null && (
        <PanelError title="No se pudieron cargar los webhooks" error={error} onRetry={() => void refetch()} />
      )}
      {isPending && <Skeleton className="h-24 w-full rounded-xl" />}
      {!isPending && error == null && !data.length && (
        <PanelEmpty title="Sin webhooks" hint="No hay ningún webhook registrado en la instancia." />
      )}
      <div className="space-y-3">
        {data?.map((webhook) => (
          <WebhookRow key={webhook.id} webhook={webhook} />
        ))}
      </div>
    </section>
  );
}
