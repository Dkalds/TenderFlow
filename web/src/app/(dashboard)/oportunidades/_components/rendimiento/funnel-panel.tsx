"use client";

/**
 * El embudo: identificadas, presentadas y ganadas, con la tasa de conversión
 * de cada salto.
 *
 * Los tres conteos vienen de `GET /pursuits/metrics` sobre el periodo elegido;
 * las barras son proporcionales a esos totales y nada más. La unidad es la
 * **oportunidad**, no el expediente: desde la revisión `v110` un expediente
 * partido en lotes puede tener una por lote, y el propio contrato lo declara
 * (`unidad_de_conteo`), así que la pantalla no tiene que suponerlo.
 */
import { Panel, PanelEmpty, PanelLoading, PanelTitle } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { cn, formatNumber } from "@/lib/utils";

const ETAPAS = [
  {
    key: "pursuits_identified",
    label: "Identificadas",
    descripcion: "Todas las que ha abierto tu equipo.",
    sobre: null,
  },
  {
    key: "pursuits_submitted",
    label: "Presentadas",
    descripcion: "Las que llegaron a oferta.",
    sobre: { key: "pursuits_identified", nombre: "identificadas" },
  },
  {
    key: "pursuits_won",
    label: "Ganadas",
    descripcion: "Las que se cerraron como ganadas.",
    sobre: { key: "pursuits_submitted", nombre: "presentadas" },
  },
] as const;

/**
 * La conversión de una etapa sobre la anterior.
 *
 * Es el único cociente que esta pantalla calcula, y no contradice ADR-014: los
 * dos números están en el mismo payload, cuentan la misma unidad y hablan del
 * mismo periodo, así que no se inventa ninguna base de cálculo. Sin denominador
 * —cero identificadas— no hay tasa que enseñar, y se calla en vez de escribir
 * «0 %».
 */
function conversion(numerador: number, denominador: number): string | null {
  if (denominador <= 0) return null;
  return `${Math.round((numerador / denominador) * 100)} %`;
}

export function FunnelPanel({
  metrics,
  cargando,
  historico,
  onAbrirRadar,
}: {
  metrics: PursuitMetrics | undefined;
  cargando: boolean;
  /** Sin recortar por periodo: solo entonces «cero» quiere decir que no hay ninguna. */
  historico: boolean;
  onAbrirRadar: () => void;
}) {
  const max = Math.max(1, metrics?.pursuits_identified ?? 0);

  return (
    <Panel>
      <PanelTitle title="Embudo de oportunidades" hint="Cuenta oportunidades, no expedientes" />
      {cargando ? (
        <PanelLoading height={180} />
      ) : !historico && metrics?.pursuits_identified === 0 ? (
        <PanelEmpty
          title="Ninguna oportunidad en este periodo"
          hint="Elige un periodo más largo para ver las anteriores."
        />
      ) : !metrics || metrics.pursuits_identified === 0 ? (
        // Resta el relleno lateral de `PanelEmpty` para alinearlo con el título del panel.
        <div className="-mx-5 md:-mx-8">
          <PanelEmpty
            size="pagina"
            title="Todavía no hay oportunidades"
            hint="El embudo se llena al convertir señales del Radar en oportunidades."
            action={
              <Button type="button" onClick={onAbrirRadar}>
                Abrir el Radar
              </Button>
            }
            muestra={ETAPAS.map(({ label, descripcion }) => ({ titulo: label, descripcion }))}
          />
        </div>
      ) : (
        <div className="space-y-4 pt-1">
          {ETAPAS.map((etapa, index) => {
            const valor = metrics[etapa.key];
            const tasa = etapa.sobre ? conversion(valor, metrics[etapa.sobre.key]) : null;
            return (
              <div key={etapa.key}>
                <div className="mb-1 flex flex-wrap items-baseline gap-x-2">
                  <span className="tf-tnum font-display text-tf-title font-semibold">{formatNumber(valor)}</span>
                  <span className="text-tf-body">{etapa.label}</span>
                  {tasa && etapa.sobre ? (
                    // La tasa va pegada a su etapa y no en una tarjeta aparte:
                    // sin el nombre del denominador al lado, un «58 %» suelto
                    // no dice sobre qué se mide.
                    <span className="text-tf-meta ml-auto font-semibold">
                      {tasa} de las {etapa.sobre.nombre}
                    </span>
                  ) : null}
                </div>
                <div className="bg-secondary/60 h-7 overflow-hidden rounded-md">
                  {/* Sin transición: al cambiar de periodo la barra se pinta ya
                      en su valor (docs/frontend-motion.md, «Qué NO animar»). */}
                  <div
                    className={cn(
                      "h-full rounded-md",
                      index === 0 && "bg-primary-ramp-2",
                      index === 1 && "bg-primary-ramp-3",
                      index === 2 && "bg-primary",
                    )}
                    style={{ width: `${Math.max(valor > 0 ? 2 : 0, (valor / max) * 100)}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}
