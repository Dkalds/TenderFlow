import type { Schemas } from "@/lib/api-types";
import { formatNumber, formatPercent } from "@/lib/utils";

export function SenalesOrgano({ kpis }: { kpis: Schemas["OrganoKpis"] }) {
  return (
    <div className="text-tf-meta space-y-1">
      <p>
        Peso mediano del precio:{" "}
        {kpis.peso_mediano == null ? "sin muestra suficiente" : formatPercent(kpis.peso_mediano)} (
        {formatNumber(kpis.con_peso ?? 0)} de {formatNumber(kpis.total_licitaciones)} con peso publicado, mínimo 5).
      </p>
      <p>
        Expedientes con solvencia publicada: {formatNumber(kpis.con_solvencia ?? 0)} · Con modificaciones vinculadas:{" "}
        {formatNumber(kpis.modificadas ?? 0)}.
      </p>
      <p>Fin publicado en los próximos seis meses: {formatNumber(kpis.fin_proximo ?? 0)}. No implica renovación.</p>
      <p className="text-muted-foreground">
        Solo cuenta lo identificado en las fuentes. La ausencia de registros no descarta requisitos ni prórrogas.
      </p>
    </div>
  );
}
