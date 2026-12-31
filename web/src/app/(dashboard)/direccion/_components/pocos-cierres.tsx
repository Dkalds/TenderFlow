/**
 * Resultado con menos de `n_minimo` cierres en todo el histórico: ninguna tasa.
 * Cuántos faltan y, al lado, las ofertas que los darían en cuanto se apunten.
 */
import type { Schemas } from "@/lib/api-types";
import { ApuntarResultados } from "./apuntar-resultados";
import { CincoCierres } from "./cinco-cierres";
import { HistorialPublico } from "./historial-publico";

export function PocosCierres({ cuadro }: { cuadro: Schemas["CuadroDireccion"] }) {
  // Las de todo el histórico: `ganadas` a secas es del periodo.
  const ganadas = Math.min(cuadro.probabilidades_etapa?.[0]?.ganadas ?? 0, cuadro.cierres_historico);
  return (
    <div className="grid gap-x-18 gap-y-9 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.7fr)]">
      <div className="space-y-6">
        <CincoCierres ganadas={ganadas} perdidas={cuadro.cierres_historico - ganadas} minimo={cuadro.n_minimo} />
        {cuadro.historial_publico ? (
          <div className="text-tf-body text-muted-foreground max-w-prose">
            <HistorialPublico historial={cuadro.historial_publico} organizationId={cuadro.organization_id} />
          </div>
        ) : null}
      </div>
      <ApuntarResultados
        pendientes={cuadro.pendientes_resultado_muestra ?? []}
        total={cuadro.pendientes_resultado}
        presentadas={cuadro.cumbre?.presentadas}
      />
    </div>
  );
}
