"use client";

import * as React from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { cn, EMPTY, formatCompactCurrency, formatDate, formatNumber } from "@/lib/utils";
import { Panel, PanelError, PanelTitle, StatCell, StatStrip } from "@/components/console/panel";
import { RadarQualityTabla } from "@/components/pursuits/radar-quality";
import type { PursuitMetrics } from "@/hooks/use-pursuits";
import { perdidasAnteOtro } from "@/lib/motivos-perdida";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { useMetricasPeriodo } from "../_hooks/use-metricas-periodo";
import { PERIODO_POR_DEFECTO, periodoDeUrl, rangoDePeriodo, type PeriodoClave } from "@/lib/periodo";
import { FunnelPanel } from "./rendimiento/funnel-panel";
import { CierresPorMotivo, faltanCierres } from "./rendimiento/perdidas-por-motivo";
import { PeriodoSelector } from "@/components/console/periodo-selector";
import { ValorPonderado } from "./rendimiento/valor-ponderado";

/**
 * Rendimiento — métricas reproducibles del funnel de pursuits.
 *
 * Vista `?vista=rendimiento` de Oportunidades. Hasta 2026-09-20 era «Embudo»
 * en Mi Pipeline; vive aquí porque responde a una pregunta sobre las
 * oportunidades propias —cómo va el embudo— y no a «qué vence». El
 * `?vista=embudo` viejo lo reenvía la página de `/mi-pipeline`.
 *
 * `GET /pursuits/metrics` existía desde la Fase 1 y ninguna superficie lo
 * pintaba entero. Todos los números (conteos, win rate, importe, mediana de
 * decisión, calidad del Radar) vienen del backend sobre el periodo pedido;
 * aquí solo se dibujan barras proporcionales a esos totales.
 *
 * **El periodo es del espacio, no del componente**: vive en `?periodo=` y se
 * escribe con `replace`, igual que `?vista=`. Así una ventana concreta se
 * comparte y sobrevive a la recarga, y el botón «atrás» no se llena de clics de
 * filtro. Tampoco pasa por el servidor (`lib/url-superficial.ts`): ningún
 * Server Component lee `periodo`, y la consulta de la ventana nueva la lanza
 * `useMetricasPeriodo` desde aquí. `rangoDePeriodo` sólo traduce la elección a
 * `period_from`/`period_to`: quien recorta el dataset es el backend (ADR-014).
 *
 * Los cuatro paneles hablan **de la misma ventana** —el backend filtra las
 * mismas filas para todo— y por eso la ventana se declara una vez, arriba, y no
 * en cada título.
 */

function mediana(horas: number | null | undefined): string {
  if (horas == null) return EMPTY;
  if (horas >= 48) return `${formatNumber(Math.round(horas / 24))} días`;
  return `${formatNumber(Math.round(horas))} h`;
}

/** Las fechas que devolvió el backend. Sin ellas es el histórico, que ya lo dice el selector. */
function ventanaDelPayload(metrics: PursuitMetrics | undefined): string | null {
  if (!metrics?.period_from) return null;
  const desde = formatDate(metrics.period_from.slice(0, 10));
  const hasta = metrics.period_to && formatDate(metrics.period_to.slice(0, 10));
  return hasta ? `Del ${desde} al ${hasta}` : `Desde el ${desde}`;
}

export default function RendimientoView() {
  const router = useRouter();
  const params = useSearchParams();
  const periodo = periodoDeUrl(params.get("periodo"));
  // `new Date()` en cada render no desestabiliza la clave de la consulta:
  // `rangoDePeriodo` trunca al día, así que la ventana es la misma cadena
  // durante toda la sesión (el porqué, en `lib/periodo.ts`).
  // eslint-disable-next-line react-hooks/purity -- ver arriba
  const rango = rangoDePeriodo(periodo, new Date());
  const { data, isPending, error, refetch } = useMetricasPeriodo(rango);

  const cambiarPeriodo = React.useCallback((siguiente: PeriodoClave) => {
    const search = queryActual();
    // El histórico es el valor por defecto: se quita del enlace en vez de
    // escribirlo, para que la URL canónica de la vista siga siendo la corta.
    if (siguiente === PERIODO_POR_DEFECTO) search.delete("periodo");
    else search.set("periodo", siguiente);
    reemplazarQuery(search);
  }, []);

  if (error) {
    return (
      <PanelError title="No se pudo cargar el rendimiento" error={error} onRetry={() => void refetch()} height={320} />
    );
  }

  const conDatos = isPending || (data?.pursuits_identified ?? 0) > 0;
  const perdidas = data ? perdidasAnteOtro(data) : 0;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <PeriodoSelector periodo={periodo} onChange={cambiarPeriodo} />
        <p className="text-tf-meta text-muted-foreground">{ventanaDelPayload(data)}</p>
      </div>

      <StatStrip columns={5}>
        <StatCell
          label="Tasa de éxito"
          destacado
          className="col-span-2"
          loading={isPending}
          value={data?.win_rate != null ? `${Math.round(data.win_rate * 100)} %` : EMPTY}
          // Con la muestra al lado, un 100 % de un solo cierre no engaña.
          hint={
            data
              ? `${formatNumber(data.pursuits_won)} ${data.pursuits_won === 1 ? "ganada" : "ganadas"} y ${formatNumber(perdidas)} ${perdidas === 1 ? "perdida" : "perdidas"}`
              : "Sobre ganadas y perdidas"
          }
        />
        <StatCell
          label="Importe adjudicado"
          loading={isPending}
          value={data ? formatCompactCurrency(data.awarded_amount_eur) : EMPTY}
          hint="Suma de las ganadas"
        />
        <StatCell
          label="Mediana de decisión"
          loading={isPending}
          value={mediana(data?.median_decision_time_hours)}
          // El pie de la celda corta en una línea: a 1024 se perdía el final.
          hint={<span className="whitespace-normal">De identificada a Go/No-Go</span>}
        />
        <StatCell
          label="Perdidas"
          // Tras la destacada quedan tres: a dos columnas, esta cierra la fila.
          className="max-lg:col-span-2"
          loading={isPending}
          value={data ? formatNumber(perdidas) : EMPTY}
          hint={
            <span className="whitespace-normal">
              {data?.pursuits_desiertas
                ? `Aparte, ${formatNumber(data.pursuits_desiertas)} desiertas o anuladas`
                : "Con resultado final conocido"}
            </span>
          }
        />
      </StatStrip>

      <div className="grid gap-4 lg:grid-cols-5">
        <div className={cn("grid", conDatos ? "lg:col-span-3" : "lg:col-span-5")}>
          <FunnelPanel metrics={data} cargando={isPending} onAbrirRadar={() => router.push("/radar")} />
        </div>
        {conDatos && data ? (
          <div className="grid lg:col-span-2">
            <ValorPonderado metrics={data} />
          </div>
        ) : null}
      </div>

      {conDatos && data ? <MotivosYRadar metrics={data} /> : null}
    </div>
  );
}

/**
 * Por qué se pierde, y si lo que el Radar puso arriba es lo que el equipo ganó.
 *
 * `radar_quality` es la otra mitad del rendimiento: el embudo dice cuánto se
 * convierte y esto dice si se está trabajando lo que había que trabajar. Cuando
 * el backend no manda la métrica —ninguna oportunidad con banda sellada— se
 * dice; no se pinta una tabla de ceros.
 *
 * Si ninguna de las dos cosas tiene todavía muestra comparten un panel: dos
 * hojas para decir dos veces que no hay datos es hueco, no información.
 */
function MotivosYRadar({ metrics }: { metrics: PursuitMetrics }) {
  const faltan = faltanCierres(metrics);
  const radar = (
    <div>
      <PanelTitle title="Calidad del Radar" hint="Qué pasó con lo que cada banda puso por delante" />
      <RadarQualityTabla calidad={metrics.radar_quality} />
    </div>
  );
  if (faltan && !metrics.radar_quality?.bandas?.length) {
    return (
      <Panel className="grid gap-x-10 gap-y-6 lg:grid-cols-2">
        {faltan}
        {radar}
      </Panel>
    );
  }
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      {faltan ? <Panel>{faltan}</Panel> : <CierresPorMotivo metrics={metrics} />}
      {/* Con los dos repartos delante es el tercero: solo en su fila, la ocupa entera. */}
      <Panel className="lg:odd:last:col-span-2">{radar}</Panel>
    </div>
  );
}
