import { ExternalLink } from "lucide-react";

import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import type { Schemas } from "@/lib/api-types";
import { urlHttp } from "@/lib/url-http";
import { formatDia, formatNumber } from "@/lib/utils";

type Pago = Schemas["PagoAdministracion"];

function plazo(dias: number): string {
  if (dias < 1) return "Paga en menos de un día";
  const enteros = Math.round(dias);
  return `Paga a ${formatNumber(enteros)} ${enteros === 1 ? "día" : "días"}`;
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
        . La referencia legal son 30 días. Es la media de toda la entidad, no de este órgano ni de un contrato.
      </span>
    </>
  );
}
