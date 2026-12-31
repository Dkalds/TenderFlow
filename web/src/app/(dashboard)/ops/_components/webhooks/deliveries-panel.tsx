"use client";

/**
 * Historial de entregas de un webhook: donde se ve si la integración está entregando de
 * verdad o lleva días devolviendo 500. Reenviar una se hace desde Equipo › Conexiones.
 */

import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Th } from "@/components/ui/table";
import { useWebhookDeliveries, type WebhookDelivery } from "@/hooks/use-webhooks";
import { formatDate } from "./formato";

function Resultado({ delivery }: { delivery: WebhookDelivery }) {
  // `pending` es una entrega en cola de reintento: su último intento falló,
  // pero todavía no está perdida, y «Fallo» diría que sí.
  if (delivery.estado === "pending") {
    return (
      <Badge variant="warning" size="sm">
        En cola
        {delivery.status_code != null && delivery.status_code !== 0 && ` · ${delivery.status_code}`}
      </Badge>
    );
  }
  return (
    <Badge variant={delivery.success ? "success" : "destructive"} size="sm">
      {delivery.success ? "OK" : "Fallo"}
      {delivery.status_code != null && ` · ${delivery.status_code}`}
    </Badge>
  );
}

export function DeliveriesPanel({
  webhookId,
  organizationId,
}: {
  webhookId: number;
  /** Organización del webhook: las rutas por id la buscan en la query. */
  organizationId: number | null;
}) {
  const { data, isPending, error, refetch } = useWebhookDeliveries(webhookId, organizationId);

  if (isPending) return <Skeleton className="h-20 w-full" />;
  // Sin esto, un fallo al leer el historial se pintaba como «sin entregas»:
  // justo la lectura contraria a la que esta tabla existe para dar.
  if (error) {
    return (
      <PanelError
        variant="inline"
        title="No se pudo cargar el historial de entregas"
        error={error}
        onRetry={() => void refetch()}
      />
    );
  }
  if (!data?.length) {
    return <PanelEmpty size="sm" title="Sin entregas todavía" hint="Aparecerán aquí cuando llegue el primer evento." />;
  }

  return (
    <div className="overflow-x-auto">
      <table className="text-tf-meta w-full">
        <thead className="border-divider border-b">
          <tr>
            <Th className="px-3 py-2 text-left">Evento</Th>
            <Th className="px-3 py-2 text-left">Resultado</Th>
            <Th className="px-3 py-2 text-left">Cuándo</Th>
          </tr>
        </thead>
        <tbody>
          {data.map((delivery) => (
            <tr key={delivery.id} className="border-divider-subtle border-b last:border-0">
              <td className="px-3 py-2 font-mono">{delivery.event_type}</td>
              <td className="px-3 py-2">
                <Resultado delivery={delivery} />
              </td>
              <td className="text-muted-foreground px-3 py-2">{formatDate(delivery.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
