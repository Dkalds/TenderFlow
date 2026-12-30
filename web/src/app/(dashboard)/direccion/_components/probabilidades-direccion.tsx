"use client";

/**
 * ¿Las probabilidades con las que se pondera el pipeline se parecen a lo que
 * pasa de verdad? La que se usa en cada etapa, frente a la que sale de los
 * cierres de la propia organización.
 *
 * La observada llega del backend, con su mínimo (`services/direccion_prevision.py`).
 * **No se aplica sola**: cambia el valor ponderado que ve todo el equipo, así que
 * lo decide una persona con el botón. Las etapas sin base se quedan como están.
 */
import { EnlaceIr, Panel, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useUpdateOrganizationSettings } from "@/hooks/use-organization-settings";
import type { Schemas } from "@/lib/api-types";
import { etiquetaEtapa } from "@/lib/pipeline-ponderado";
import { toast } from "@/lib/toast";
import { formatNumber } from "@/lib/utils";

type Etapa = Schemas["ProbabilidadEtapa"];

export function ProbabilidadesDireccion({ etapas, organizationId }: { etapas: Etapa[]; organizationId: number }) {
  const guardar = useUpdateOrganizationSettings(organizationId);
  if (etapas.length === 0) return null;
  const distintas = etapas.filter((etapa) => etapa.observada != null && etapa.observada !== etapa.usada);
  const sinBase = etapas.every((etapa) => etapa.observada == null);

  const usarObservadas = async () => {
    try {
      await guardar.mutateAsync((guardados) => ({
        probabilidades_etapa: {
          ...guardados.probabilidades_etapa,
          ...Object.fromEntries(distintas.map((etapa) => [etapa.etapa, etapa.observada ?? etapa.usada])),
        },
      }));
      toast.success("Probabilidades actualizadas. El valor ponderado ya las usa.");
    } catch {
      // El aviso lo da el global de mutaciones, con el `meta.errorTitle` del hook.
    }
  };

  return (
    <Panel>
      <PanelTitle as="h2" title="¿Aciertan las probabilidades?" hint="Todo el histórico" />
      <p className="text-tf-body text-muted-foreground mb-3">
        El valor ponderado multiplica cada importe por la probabilidad de su etapa.{" "}
        {sinBase
          ? `Tu histórico se compara a partir de ${etapas[0].n_minimo} cierres por etapa.`
          : "Al lado, la parte de lo que pasó por la etapa que acabó ganada."}
      </p>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Etapa</TableHead>
            <TableHead className="text-right">Se usa</TableHead>
            <TableHead className="text-right">Tu histórico</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {etapas.map((etapa) => (
            <TableRow key={etapa.etapa}>
              <TableCell>{etiquetaEtapa(etapa.etapa)}</TableCell>
              <TableCell className="tf-tnum text-right">{etapa.usada} %</TableCell>
              <TableCell className="tf-tnum text-right">
                {etapa.observada != null ? (
                  <>
                    <span className="font-semibold">{etapa.observada} %</span>
                    <span className="text-muted-foreground">
                      {" "}
                      · {formatNumber(etapa.ganadas)}/{formatNumber(etapa.n)}
                    </span>
                  </>
                ) : (
                  <span className="text-muted-foreground">
                    Sin base ({formatNumber(etapa.n)}/{etapa.n_minimo})
                  </span>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        {distintas.length > 0 ? (
          <Button variant="outline" size="sm" disabled={guardar.isPending} onClick={() => void usarObservadas()}>
            {guardar.isPending ? "Guardando…" : "Usar las de tu histórico"}
          </Button>
        ) : null}
        <EnlaceIr href="/equipo?tab=organizacion#probabilidades">Editarlas en Equipo</EnlaceIr>
      </div>
    </Panel>
  );
}
