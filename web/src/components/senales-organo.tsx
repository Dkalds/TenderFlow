import { ROTULO_DATO } from "@/components/console/panel";
import type { Schemas } from "@/lib/api-types";
import { cn, formatNumber, formatPercent } from "@/lib/utils";

export function SenalesOrgano({ kpis }: { kpis: Schemas["OrganoKpis"] }) {
  const senales = [
    {
      rotulo: "Peso mediano del precio",
      valor: kpis.peso_mediano == null ? "Sin muestra" : formatPercent(kpis.peso_mediano),
      nota: `${formatNumber(kpis.con_peso ?? 0)} de ${formatNumber(kpis.total_licitaciones)} con peso publicado, mínimo 5`,
      vacio: kpis.peso_mediano == null,
    },
    {
      rotulo: "Con solvencia publicada",
      valor: formatNumber(kpis.con_solvencia ?? 0),
      vacio: !kpis.con_solvencia,
    },
    {
      rotulo: "Con modificaciones vinculadas",
      valor: formatNumber(kpis.modificadas ?? 0),
      vacio: !kpis.modificadas,
    },
    {
      rotulo: "Fin publicado en seis meses",
      valor: formatNumber(kpis.fin_proximo ?? 0),
      nota: "No implica renovación",
      vacio: !kpis.fin_proximo,
    },
  ];
  return (
    // Por el ancho de su hueco y no por el de la ventana: en Mercado vive en una columna.
    <div className="@container">
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 @3xl:grid-cols-4">
        {senales.map(({ rotulo, valor, nota, vacio }) => (
          <div key={rotulo} className="min-w-0">
            <dt className={ROTULO_DATO}>{rotulo}</dt>
            <dd>
              <span
                className={cn(
                  "tf-tnum text-tf-lede block",
                  vacio ? "text-muted-foreground" : "font-display font-semibold",
                )}
              >
                {valor}
              </span>
              {nota && <span className="text-tf-micro text-muted-foreground block">{nota}</span>}
            </dd>
          </div>
        ))}
      </dl>
      <p className="text-tf-micro text-muted-foreground mt-3">
        Solo cuenta lo identificado en las fuentes. La ausencia de registros no descarta requisitos ni prórrogas.
      </p>
    </div>
  );
}
