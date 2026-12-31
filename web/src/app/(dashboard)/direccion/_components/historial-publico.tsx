/**
 * Lo que ya se sabe de la empresa antes de registrar ningún cierre: los
 * contratos que ganó según las adjudicaciones publicadas, por su NIF.
 *
 * Sólo dice lo que **ganó**. Las derrotas no se publican por licitador en la
 * mayoría de fuentes, así que de aquí no sale ninguna tasa de éxito, y el panel
 * lo dice para que nadie la calcule de cabeza.
 */
import Link from "next/link";

import { EnlaceIr, Panel, PanelTitle } from "@/components/console/panel";
import { useOrganizations } from "@/hooks/use-organization";
import type { Schemas } from "@/lib/api-types";
import { EMPTY, formatCompactCurrency, formatCurrency, formatDate, formatNumber } from "@/lib/utils";

type Historial = Schemas["HistorialPublico"];

export function HistorialPublico({ historial, organizationId }: { historial: Historial; organizationId: number }) {
  const muestra = historial.muestra ?? [];
  // La personal no declara NIF: mandarla a declararlo acaba en una pantalla sin ese panel.
  const personal = useOrganizations().data?.find((org) => org.id === organizationId)?.is_personal === true;
  if (historial.nifs === 0 && personal) {
    return (
      <Panel>
        <PanelTitle as="h2" title="Contratos que ya has ganado" />
        <p className="text-tf-body max-w-[80ch]">
          El NIF se declara en una organización de equipo. Crea la tuya y aquí saldrán los contratos que ganó en los
          últimos años, según las adjudicaciones publicadas y sin registrar nada a mano.
        </p>
        <EnlaceIr href="/equipo?tab=organizacion#nueva-organizacion" className="mt-3">
          Crear la organización en Equipo
        </EnlaceIr>
      </Panel>
    );
  }
  if (historial.nifs === 0) {
    return (
      <Panel>
        <PanelTitle as="h2" title="Contratos que ya has ganado" />
        <p className="text-tf-body max-w-[80ch]">
          Declara el NIF de tu empresa y aquí saldrán los contratos que ganó en los últimos años, según las
          adjudicaciones publicadas y sin registrar nada a mano.
        </p>
        <EnlaceIr href="/equipo?tab=organizacion#nif" className="mt-3">
          Declarar el NIF en Equipo
        </EnlaceIr>
      </Panel>
    );
  }
  return (
    <Panel>
      <PanelTitle
        as="h2"
        title="Contratos que ya has ganado"
        hint={`Publicados a tu NIF desde el ${formatDate(historial.desde)}`}
      />
      {historial.contratos === 0 ? (
        <p className="text-tf-body max-w-[80ch]">
          No hay adjudicaciones publicadas a tu NIF en ese plazo.
          {personal ? null : (
            <>
              {" "}
              Si tu empresa concurre con otro, añádelo en{" "}
              <Link href="/equipo?tab=organizacion#nif" className="text-primary hover:underline">
                Equipo
              </Link>
              .
            </>
          )}
        </p>
      ) : (
        <>
          <p className="tf-tnum text-tf-body">
            <span className="font-display text-tf-title font-semibold">{formatNumber(historial.contratos)}</span>{" "}
            {historial.contratos === 1 ? "contrato" : "contratos"} por{" "}
            <span className="font-display text-tf-title font-semibold">{formatCurrency(historial.importe_eur)}</span>
            {historial.contratos > muestra.length ? ". Los de más importe:" : "."}
          </p>
          <ul className="divide-divider-subtle text-tf-body mt-2 divide-y">
            {muestra.map((contrato) => (
              <li key={contrato.licitacion_id} className="flex items-baseline justify-between gap-3 py-2">
                <Link
                  href={`/detalle?lic=${encodeURIComponent(contrato.licitacion_id)}`}
                  className="min-w-0 truncate hover:underline"
                >
                  {contrato.organo}
                </Link>
                <span className="tf-tnum text-muted-foreground flex-none">
                  {contrato.importe_eur != null ? formatCompactCurrency(contrato.importe_eur) : EMPTY} ·{" "}
                  {formatDate(contrato.fecha)}
                </span>
              </li>
            ))}
          </ul>
          <p className="text-tf-meta text-muted-foreground mt-2">
            Las ofertas que no ganaste no se publican: de aquí no sale una tasa de éxito.
          </p>
        </>
      )}
    </Panel>
  );
}
