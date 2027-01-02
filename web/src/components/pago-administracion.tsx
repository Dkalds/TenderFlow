import { ExternalLink } from "lucide-react";

import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import type { Schemas } from "@/lib/api-types";
import { urlHttp } from "@/lib/url-http";
import { formatDia, formatNumber } from "@/lib/utils";

type Pago = Schemas["PagoAdministracion"];

/** Con un decimal: 30,4 no es «30» al lado del máximo legal de 30. */
function plazo(dias: number): string {
  return dias < 1 ? "Menos de un día de media" : `${formatNumber(dias, "es-ES", { decimales: 1 })} días de media`;
}

/** A cuántos días paga una administración, según Hacienda, con de quién y de cuándo es. */
export function PagoAdministracion({ pago }: { pago: Pago }) {
  const fuente = urlHttp(pago.fuente_url);
  return (
    <>
      <span className="tf-tnum font-medium">{plazo(pago.dias)}</span>
      <span className="text-muted-foreground text-tf-meta block font-normal text-pretty">
        {pago.administracion}, {formatDia(`${pago.periodo}-01`, { month: "long", year: "numeric" })},{" "}
        {fuente ? (
          <a
            href={fuente}
            target="_blank"
            rel="noopener noreferrer"
            className="text-primary whitespace-nowrap hover:underline"
          >
            Ministerio de Hacienda
            <ExternalLink className="ml-1 inline size-3 align-[-1px]" aria-hidden="true" />
            <AvisoPestanaNueva />
          </a>
        ) : (
          "Ministerio de Hacienda"
        )}
        . Por lo general se cuenta desde que aprueba lo entregado, no desde la factura, e incluye lo que aún debe. La
        ley le da 30 días desde esa aprobación. Es la media de toda la entidad, no de este órgano ni de un contrato.
      </span>
    </>
  );
}
