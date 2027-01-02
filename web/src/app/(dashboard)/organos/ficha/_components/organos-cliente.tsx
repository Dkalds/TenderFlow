import Link from "next/link";

import { ROTULO_DATO, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Th } from "@/components/ui/table";
import type { OrganoCifras } from "@/hooks/use-organos";
import { hrefAbiertas } from "@/lib/plazo-licitaciones";
import { cn, formatCompactCurrency, formatNumber, formatPercent } from "@/lib/utils";

import { formatDias } from "./cifras";

const ENLACE = "diana-tactil hover:text-primary underline-offset-4 hover:underline";

const abiertas = (o: OrganoCifras) =>
  o.abiertas > 0 ? (
    <Link href={hrefAbiertas({ q: o.organo })} className={ENLACE}>
      {formatNumber(o.abiertas)}
    </Link>
  ) : (
    formatNumber(o.abiertas)
  );

const COLUMNAS: { rotulo: string; valor: (o: OrganoCifras) => React.ReactNode }[] = [
  { rotulo: "Abiertas", valor: abiertas },
  { rotulo: "Vencen en 12 meses", valor: (o) => formatNumber(o.vencen) },
  { rotulo: "Licitaciones", valor: (o) => formatNumber(o.licitaciones) },
  { rotulo: "Importe total", valor: (o) => formatCompactCurrency(o.importe) },
  { rotulo: "Adjudicadas", valor: (o) => formatPercent(o.adjudicadas_pct, 0) },
  { rotulo: "Días hasta adjudicar", valor: (o) => formatDias(o.dias_adjudicar) },
];

/**
 * Los órganos de un cliente, cada uno con sus cifras. Sin fila de totales: la API no los
 * suma, y una licitación de dos órganos contaría dos veces (ADR-014).
 */
export function OrganosCliente({ organos }: { organos: readonly OrganoCifras[] }) {
  return (
    <div className={cn(SUPERFICIE_PANEL, "overflow-hidden")}>
      <table aria-label="Sus órganos" className="text-tf-body w-full tabular-nums max-md:block">
        <thead className="border-divider border-b max-md:sr-only">
          <tr>
            <Th className="py-2.5 pl-5 text-left">Sus órganos</Th>
            {COLUMNAS.map(({ rotulo }) => (
              <Th key={rotulo} className="px-3 py-2.5 text-right text-balance last:pr-5">
                {rotulo}
              </Th>
            ))}
          </tr>
        </thead>
        <tbody className="max-md:block">
          {organos.map((organo) => (
            <tr
              key={organo.organo_norm}
              className="border-divider-subtle border-b last:border-0 max-md:grid max-md:grid-cols-2 max-md:gap-x-4 max-md:gap-y-3 max-md:p-4"
            >
              <th
                scope="row"
                className="text-left font-medium text-pretty max-md:col-span-2 md:w-[36%] md:py-2.5 md:pr-3 md:pl-5"
              >
                {organo.organo}
              </th>
              {COLUMNAS.map(({ rotulo, valor }) => (
                <td key={rotulo} className="align-top md:px-3 md:py-2.5 md:text-right md:last:pr-5">
                  {/* En móvil la cabecera de la tabla no se ve: cada cifra lleva su rótulo. */}
                  <span aria-hidden="true" className={cn(ROTULO_DATO, "block md:hidden")}>
                    {rotulo}
                  </span>
                  {valor(organo)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
