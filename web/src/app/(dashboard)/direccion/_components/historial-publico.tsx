/**
 * Lo que ya se sabe de la empresa sin registrar nada: los contratos que ganó
 * según las adjudicaciones publicadas a su NIF, o cómo declararlo.
 *
 * Solo dice lo que **ganó**. Las derrotas no se publican por licitador en la
 * mayoría de fuentes, así que de aquí no sale ninguna tasa de éxito.
 */
import Link from "next/link";

import { useOrganizations } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";
import { dinero } from "../_lib/cumbre";

export function HistorialPublico({
  historial,
  organizationId,
}: {
  historial: Schemas["HistorialPublico"];
  organizationId: number;
}) {
  // La personal no declara NIF: mandarla a declararlo acaba en una pantalla sin ese panel.
  const personal = useOrganizations().data?.find((org) => org.id === organizationId)?.is_personal === true;
  if (historial.nifs === 0) {
    return (
      <p>
        {personal ? "Crea la organización de tu empresa con su NIF" : "Declara el NIF de tu empresa"} y verás aquí los
        contratos que ya ganó, según los datos públicos.{" "}
        <Link
          href={personal ? "/equipo?tab=organizacion#nueva-organizacion" : "/equipo?tab=organizacion#nif"}
          className="inline-flex min-h-11 items-center underline underline-offset-2 md:min-h-0"
        >
          {personal ? "Crear la organización" : "Declarar el NIF"}
        </Link>
      </p>
    );
  }
  const desde = historial.desde.slice(0, 4);
  if (historial.contratos === 0) {
    return (
      <p>
        No hay contratos publicados a tu NIF desde {desde}.{" "}
        {personal ? null : (
          <Link href="/equipo?tab=organizacion#nif" className="underline underline-offset-2">
            Añadir otro NIF
          </Link>
        )}
      </p>
    );
  }
  return (
    <p>
      Desde {desde} has ganado {formatNumber(historial.contratos)}{" "}
      {historial.contratos === 1 ? "contrato" : "contratos"} por {dinero(historial.importe_eur)}, según los datos
      públicos. Las ofertas que no ganaste no se publican: no cuentan para saber cuánto ganas.
    </p>
  );
}
