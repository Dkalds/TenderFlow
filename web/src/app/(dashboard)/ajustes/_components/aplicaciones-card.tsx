"use client";

/**
 * Aplicaciones conectadas: los clientes MCP que autorizaste a consultar
 * TenderFlow en tu nombre.
 *
 * Autorizar uno era un clic en `/oauth/authorize` y retirarlo no se podía: los
 * tokens se renuevan solos, así que la única salida era cambiar la contraseña y
 * cortar todo lo demás.
 */

import { ErrorDeAccion } from "@/components/console/aviso-reautenticacion";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useClientesConectados, useDesconectarCliente } from "@/hooks/use-ajustes";
import { formatDateTime, formatRelativeTime } from "@/lib/utils";
import { BloqueAjuste } from "./bloque-ajuste";

export function AplicacionesCard() {
  const { data, isPending, error, refetch } = useClientesConectados();
  const desconectar = useDesconectarCliente();
  const clientes = data?.items ?? [];

  return (
    <BloqueAjuste
      titulo="Aplicaciones conectadas"
      explicacion="Consultan TenderFlow en tu nombre. Al desconectar una, deja de entrar hasta que la vuelvas a autorizar."
    >
      {isPending ? (
        <Skeleton className="h-16 w-full rounded-md" />
      ) : error ? (
        <PanelError
          variant="inline"
          title="No se pudieron cargar tus aplicaciones"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : clientes.length === 0 ? (
        <PanelEmpty
          size="linea"
          title="No has conectado ninguna aplicación"
          hint="Si autorizas a un asistente de IA a consultar TenderFlow en tu nombre, aparecerá aquí para poder desconectarlo."
        />
      ) : (
        <ul className="divide-divider divide-y">
          {clientes.map((cliente) => {
            const nombre = cliente.client_name || "Aplicación sin nombre";
            return (
              <li key={cliente.id} className="flex items-center justify-between gap-3 py-3 first:pt-0 last:pb-0">
                <div className="min-w-0">
                  <p className="text-tf-body truncate font-medium">{nombre}</p>
                  {cliente.organization_id != null && cliente.connected_at ? (
                    <p className="text-tf-meta mt-0.5">
                      Consulta {cliente.organization_name || "una organización que ya no existe"} · Conectada el{" "}
                      {formatDateTime(new Date(cliente.connected_at))}
                    </p>
                  ) : null}
                  <p className="text-tf-meta text-muted-foreground mt-0.5">
                    Acceso renovado {formatRelativeTime(cliente.renewed_at)} · Caduca{" "}
                    {formatDateTime(new Date(cliente.expires_at))} si no se renueva
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  aria-label={`Desconectar ${nombre}`}
                  disabled={desconectar.isPending && desconectar.variables === cliente.id}
                  onClick={() => desconectar.mutate(cliente.id)}
                >
                  Desconectar
                </Button>
              </li>
            );
          })}
        </ul>
      )}
      {desconectar.error && (
        <div className="mt-3">
          <ErrorDeAccion error={desconectar.error} accion="desconectar la aplicación" />
        </div>
      )}
    </BloqueAjuste>
  );
}
