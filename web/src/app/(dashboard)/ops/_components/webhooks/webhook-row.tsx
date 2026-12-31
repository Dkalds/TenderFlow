"use client";

/**
 * Ficha de un webhook en la lista global: de qué organización es, a qué eventos escucha,
 * en qué formato entrega y cómo le está yendo. Sin acciones: ver `webhooks-view`.
 */

import * as React from "react";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Panel } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { WebhookAmpliado } from "../../_hooks/use-webhooks-ambito";
import { DeliveriesPanel } from "./deliveries-panel";
import { FORMATO_LABEL, formatDate } from "./formato";

export function WebhookRow({ webhook }: { webhook: WebhookAmpliado }) {
  const [open, setOpen] = React.useState(false);
  const formato = webhook.formato ?? "json";
  const fallos = webhook.failure_count ?? 0;
  const idEntregas = `entregas-webhook-${webhook.id}`;

  return (
    <Panel>
      <h3 className="text-tf-body font-semibold">{webhook.name}</h3>
      <p className="text-muted-foreground text-tf-meta mt-1 truncate font-mono">{webhook.url}</p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <Badge variant={webhook.active ? "success" : "neutral"} size="sm">
          {webhook.active ? "Activo" : "Desactivado"}
        </Badge>
        {webhook.organization_name && (
          <Badge variant="neutral" size="sm">
            {webhook.organization_name}
          </Badge>
        )}
        <Badge variant="outline" size="sm">
          {FORMATO_LABEL[formato] ?? formato}
        </Badge>
        {(webhook.event_types ?? []).map((event) => (
          <Badge key={event} variant="secondary" size="sm" className="font-mono">
            {event}
          </Badge>
        ))}
        {/* Un webhook sin organización es anterior a `v108`: entrega igual, pero no lo
            ve ningún equipo. Etiquetarlo evita que alguien lo dé por perdido y cree un
            duplicado. */}
        {webhook.organization_id == null && (
          <Badge variant="outline" size="sm">
            Sin organización
          </Badge>
        )}
        {fallos > 0 && (
          <Badge variant="destructive" size="sm">
            {fallos} {fallos === 1 ? "fallo seguido" : "fallos seguidos"}
          </Badge>
        )}
      </div>
      <p className="text-muted-foreground text-tf-meta mt-2">
        Última entrega: {formatDate(webhook.last_triggered_at)}
        {webhook.last_status != null && ` · HTTP ${webhook.last_status}`}
      </p>
      <Button
        size="sm"
        variant="ghost"
        className="mt-2 -ml-2.5"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls={open ? idEntregas : undefined}
      >
        {open ? "Ocultar entregas" : "Ver entregas"}
        {open ? <ChevronUp aria-hidden="true" /> : <ChevronDown aria-hidden="true" />}
      </Button>
      {open && (
        <div id={idEntregas}>
          <DeliveriesPanel webhookId={webhook.id} organizationId={webhook.organization_id ?? null} />
        </div>
      )}
    </Panel>
  );
}
