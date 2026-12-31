import { StatCell, StatStrip } from "@/components/console/panel";
import type { OrganoCifras } from "@/hooks/use-organos";
import { diaISO, EMPTY, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

// «Licitaciones» no enlaza: la lista busca por texto e incluye las listas de contratos ya
// celebrados, y diría otra cifra. Entre las abiertas no hay ninguna de esas.
export const hrefAbiertas = (organo: string) =>
  `/detalle?solo_abiertas=true&cierre_desde=${diaISO()}&q=${encodeURIComponent(organo)}`;

export const formatDias = (dias: number | null) => (dias == null ? EMPTY : formatNumber(Math.round(dias)));

/** Las seis cifras de un órgano. Con varios van en `OrganosCliente`, cada uno en su fila. */
export function Cifras({ cifras }: { cifras: OrganoCifras }) {
  return (
    <section aria-label="Cifras">
      <StatStrip columns={6}>
        <StatCell
          label="Abiertas"
          value={formatNumber(cifras.abiertas)}
          href={cifras.abiertas > 0 ? hrefAbiertas(cifras.organo) : undefined}
        />
        <StatCell label="Vencen en 12 meses" value={formatNumber(cifras.vencen)} />
        <StatCell label="Licitaciones" value={formatNumber(cifras.licitaciones)} />
        <StatCell label="Importe total" value={formatCompactCurrency(cifras.importe)} />
        <StatCell label="Adjudicadas" value={formatPercent(cifras.adjudicadas_pct, 0)} />
        <StatCell label="Días hasta adjudicar" value={formatDias(cifras.dias_adjudicar)} />
      </StatStrip>
    </section>
  );
}
