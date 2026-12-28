"use client";

/**
 * Cabecera de una tarjeta de la cola: título (enlazado al origen cuando lo
 * hay), expediente, los metadatos como badges y la descripción colapsable.
 */

import { ChevronDown, ChevronUp, ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { Badge } from "@/components/ui/badge";
import { urlHttp } from "@/lib/url-http";
import { formatCurrency, formatDate } from "@/lib/utils";
import type { QueueItem } from "../../_lib/active-learning";

export function QueueItemHeader({
  item,
  descExpanded,
  onToggleDesc,
}: {
  item: QueueItem;
  descExpanded: boolean;
  onToggleDesc: () => void;
}) {
  const idDescripcion = `descripcion-${item.id_externo}`;
  const origen = urlHttp(item.url_origen);
  return (
    <>
      <div>
        <p className="text-tf-body leading-snug font-medium">
          {origen ? (
            <a href={origen} target="_blank" rel="noopener noreferrer" className="hover:underline">
              {item.titulo ?? "Sin título"}
              <ExternalLink className="text-muted-foreground ml-1 inline h-3 w-3" aria-hidden="true" />
              <AvisoPestanaNueva />
            </a>
          ) : (
            (item.titulo ?? "Sin título")
          )}
        </p>
        <p className="text-tf-meta text-muted-foreground mt-0.5 font-mono">{item.id_externo}</p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {item.organo && (
            <Badge variant="outline" size="sm">
              {item.organo}
            </Badge>
          )}
          {item.ccaa && (
            <Badge variant="outline" size="sm">
              {item.ccaa}
            </Badge>
          )}
          {item.cpv && (
            <Badge variant="secondary" size="sm" className="font-mono">
              CPV {item.cpv}
            </Badge>
          )}
          {item.importe != null && (
            <Badge variant="outline" size="sm">
              {formatCurrency(item.importe)}
            </Badge>
          )}
          {item.fecha_publicacion && (
            <Badge variant="outline" size="sm">
              {formatDate(item.fecha_publicacion)}
            </Badge>
          )}
          {item.tecnologia && (
            <Badge variant="info" size="sm">
              {item.tecnologia}
            </Badge>
          )}
        </div>
      </div>

      {item.descripcion && (
        <div>
          <button
            type="button"
            className="text-tf-meta text-muted-foreground hover:text-foreground flex items-center gap-1 rounded-sm"
            onClick={onToggleDesc}
            aria-expanded={descExpanded}
            aria-controls={descExpanded ? idDescripcion : undefined}
          >
            {descExpanded ? "Ocultar descripción" : "Ver descripción"}
            {descExpanded ? (
              <ChevronUp className="h-3 w-3" aria-hidden="true" />
            ) : (
              <ChevronDown className="h-3 w-3" aria-hidden="true" />
            )}
          </button>
          {descExpanded && (
            <p id={idDescripcion} className="text-tf-body text-muted-foreground mt-1 whitespace-pre-line">
              {item.descripcion}
            </p>
          )}
        </div>
      )}
    </>
  );
}
