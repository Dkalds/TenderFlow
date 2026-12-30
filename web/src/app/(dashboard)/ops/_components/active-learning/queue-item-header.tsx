"use client";

/**
 * Cabecera del expediente abierto: título (enlazado al origen cuando lo hay),
 * de quién es y por cuánto, sus códigos y la descripción colapsable.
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
        <h3 className="font-display text-tf-title leading-snug font-semibold text-balance">
          {origen ? (
            <a href={origen} target="_blank" rel="noopener noreferrer" className="hover:underline">
              {item.titulo ?? "Sin título"}
              <ExternalLink className="text-muted-foreground ml-1.5 inline h-4 w-4" aria-hidden="true" />
              <AvisoPestanaNueva />
            </a>
          ) : (
            (item.titulo ?? "Sin título")
          )}
        </h3>
        <p className="text-tf-body text-muted-foreground mt-1">
          {[
            item.organo,
            item.ccaa,
            item.importe != null ? formatCurrency(item.importe) : null,
            item.fecha_publicacion ? formatDate(item.fecha_publicacion) : null,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <p className="text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-mono">{item.id_externo}</span>
          {item.cpv && <span className="font-mono">CPV {item.cpv}</span>}
          {item.tecnologia && (
            <Badge variant="info" size="sm">
              {item.tecnologia}
            </Badge>
          )}
        </p>
      </div>

      {item.descripcion && (
        <div>
          <button
            type="button"
            className="text-tf-meta text-muted-foreground hover:text-foreground flex min-h-6 items-center gap-1 rounded-sm max-md:min-h-8"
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
