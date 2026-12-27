"use client";

/** Un adjunto del equipo en la ficha de la oportunidad: descargar, retirar y permitir su cita. */
import * as React from "react";
import { Download, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PermisoDeCita } from "@/components/pursuits/permiso-de-cita";
import { useDescargarAdjunto, useRetirarAdjunto } from "@/hooks/use-pursuit-adjuntos";
import type { Adjunto, PoliticaAdjuntos } from "@/lib/adjuntos";
import { toast } from "@/lib/toast";
import { formatDate, formatTamano } from "@/lib/utils";

export function FilaAdjunto({
  pursuitId,
  adjunto,
  puedeRetirar,
  puedeDescargar,
  politica,
}: {
  pursuitId: number;
  adjunto: Adjunto;
  puedeRetirar: boolean;
  puedeDescargar: boolean;
  politica: PoliticaAdjuntos | undefined;
}) {
  const descargar = useDescargarAdjunto();
  const retirar = useRetirarAdjunto(pursuitId);
  // Retirar en dos pasos y dentro de la fila, como borrar un comentario: sin
  // modal, pero sin que un clic perdido se lleve la propuesta de un compañero.
  const [confirmando, setConfirmando] = React.useState(false);
  const autor = adjunto.uploaded_by_name ?? "alguien que ya no está en el equipo";

  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1.5 py-2.5">
      <div className="min-w-0 flex-1">
        {/* El nombre entero y partido donde haga falta, sin recortar: dos
            versiones de la misma propuesta suelen diferir solo en el final. */}
        <p className="break-words text-tf-body font-medium">{adjunto.filename}</p>
        <p className="text-muted-foreground text-tf-meta">
          {formatTamano(adjunto.size_bytes)} · subido por {autor} el {formatDate(adjunto.created_at)}
        </p>
      </div>
      {confirmando ? (
        <div role="group" aria-label="Confirmar retirada" className="flex items-center gap-1.5 text-tf-meta">
          <span className="text-muted-foreground">¿Retirar este adjunto?</span>
          <Button
            type="button"
            size="sm"
            variant="destructive"
            disabled={retirar.isPending}
            onClick={() =>
              retirar.mutate(adjunto.id, {
                onSuccess: () => toast.success(`«${adjunto.filename}» retirado de la oportunidad`),
                onError: () => setConfirmando(false),
              })
            }
          >
            Retirar
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setConfirmando(false)}>
            Cancelar
          </Button>
        </div>
      ) : (
        <div className="flex flex-none items-center gap-1.5">
          {puedeDescargar && (
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={descargar.isPending}
              aria-label={`Descargar ${adjunto.filename}`}
              onClick={() =>
                descargar.mutate(adjunto)
              }
            >
              <Download aria-hidden="true" />
              Descargar
            </Button>
          )}
          {puedeRetirar && (
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              aria-label={`Retirar ${adjunto.filename}`}
              className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              onClick={() => setConfirmando(true)}
            >
              <Trash2 aria-hidden="true" />
            </Button>
          )}
        </div>
      )}
      {/* Debajo y a todo el ancho: en un móvil, junto a los botones no cabe. */}
      <PermisoDeCita pursuitId={pursuitId} adjunto={adjunto} puedeCambiarlo={puedeRetirar} politica={politica} />
    </li>
  );
}
