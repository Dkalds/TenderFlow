"use client";

import { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { PanelError, PanelLoading, PanelTabs, panelDePestana } from "@/components/console/panel";
import { usePublicaciones } from "../_hooks/use-publicaciones";
import { CifrasPeriodo } from "./cifras-periodo";
import { ImportesHistograma } from "./publicaciones/importes-histograma";
import { ALTO, HINTS, TABS, type Corte } from "./publicaciones/publicaciones-data";

// Ritmo y Dispersión dibujan con recharts (y recharts 3 trae redux): el chunk
// más grande que solo usa /resumen. Entran bajo demanda, como los gráficos de
// Mercado (`mercado/_components/*-graficos.tsx`), con el mismo hueco que la
// carga del dato para que el panel no salte. Importes son barras de CSS y no
// lo necesitan.
const cargandoGrafico = () => <PanelLoading height={ALTO} />;
const RitmoChart = dynamic(() => import("./publicaciones/ritmo-chart").then((modulo) => modulo.RitmoChart), {
  ssr: false,
  loading: cargandoGrafico,
});
const DispersionScatter = dynamic(
  () => import("./publicaciones/dispersion-scatter").then((modulo) => modulo.DispersionScatter),
  { ssr: false, loading: cargandoGrafico },
);

/**
 * Publicaciones del periodo — tres cortes del mismo periodo.
 *
 * La nube de puntos era el objeto más grande de la pantalla y el menos
 * accionable, por cuatro razones que sólo se ven con datos reales:
 *
 * 1. **Medía el 3 % del periodo.** `/resumen/timeline` devolvía las 1.000
 *    publicaciones **más recientes**; en el corpus real eso son **48 horas de
 *    una ventana de 30 días** (29.808 expedientes). El panel se llamaba «en el
 *    periodo» y enseñaba dos días. Arreglado en backend: el endpoint acepta
 *    `muestra=true` y reparte las 1.000 filas por toda la ventana (una de cada
 *    `ceil(total/1000)`), así que la nube pasa de cubrir 2 días a cubrir los
 *    30 pedidos. El flag es opt-in porque la tabla de «últimas publicaciones»
 *    necesita exactamente lo contrario.
 * 2. **El eje Y estaba aplastado.** El 71 % de los importes del periodo está
 *    **por debajo de 1.000 €** y el eje llegaba a 16 M: casi todos los puntos
 *    caían en la franja de 2 px pegada al eje.
 * 3. **El color por estado no informaba.** Condicionado a «publicado en los
 *    últimos días», el estado es casi constante por construcción.
 * 4. **No respondía a ninguna pregunta.** Ni ordena, ni compara, ni tiene
 *    tendencia.
 *
 * De ahí los tres cortes: **Ritmo** (publicaciones por día), **Importes** (el
 * histograma logarítmico) y **Dispersión** (la nube conservada, ahora sobre la
 * muestra repartida y con eje logarítmico). Los dos primeros salen de una sola
 * llamada agregada en backend; el detalle de las consultas y de lo que cada
 * cifra declara está en `_hooks/use-publicaciones.ts` y en cada corte.
 *
 * Aquí queda el reparto: qué corte se ve y qué estado —error, carga o dato— se
 * pinta, que es común a los tres.
 *
 * Los dos endpoints (`/analytics/trends` y `/resumen/timeline`) aplican el
 * ámbito entero. Solo aplicaban fecha, CCAA y tecnología, y el panel tenía que
 * avisar encima de qué chips no estaba mirando.
 */
export function PublicacionesPanel() {
  const [corte, setCorte] = useState<Corte>("ritmo");
  const publicaciones = usePublicaciones(corte);

  // El corte por defecto se pide ya, a la vez que su dato: `RitmoChart` no se
  // monta hasta que llega la serie, y sin esto el gráfico empezaría a
  // descargarse solo entonces.
  useEffect(() => {
    import("./publicaciones/ritmo-chart").catch(() => undefined);
  }, []);

  return (
    // Sin marco propio: va dentro del panel «Mercado hoy», bajo su tira de
    // cifras (2026-11-16, rediseño del Resumen). En columna, el corte ocupa
    // el alto que sobra cuando «Lo que sigues», al lado, es más alto.
    <div className="flex min-w-0 flex-1 flex-col">
      {/* `h3` y un tamaño menos que un `PanelTitle`: es un apartado de «Mercado
          hoy», y al mismo cuerpo se leían como dos paneles. */}
      <div className="mb-2 flex flex-wrap items-baseline gap-x-2">
        <h3 className="text-tf-body font-semibold">Publicaciones en el periodo</h3>
        <span className="text-tf-meta text-muted-foreground min-w-0">{HINTS[corte]}</span>
      </div>
      {/* La cifra del mes y los cortes en una línea. */}
      <div className="mb-2.5 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <CifrasPeriodo />
        <PanelTabs
          tabs={TABS}
          value={corte}
          onChange={setCorte}
          label="Corte de las publicaciones"
          idBase="resumen-publicaciones"
        />
      </div>

      <div {...panelDePestana("resumen-publicaciones", corte)} className="flex min-h-0 flex-1 flex-col">
        {publicaciones.error ? (
          <PanelError
            variant="inline"
            title="No se pudieron cargar las publicaciones"
            error={publicaciones.error}
            onRetry={publicaciones.refetch}
            height={ALTO}
          />
        ) : publicaciones.cargando ? (
          <PanelLoading height={ALTO} />
        ) : corte === "ritmo" ? (
          <RitmoChart
            serie={publicaciones.serie}
            serieTruncada={publicaciones.serieTruncada}
            ventana={publicaciones.ventana}
            onDia={publicaciones.acotarADia}
          />
        ) : corte === "importes" ? (
          <ImportesHistograma
            histograma={publicaciones.histograma}
            total={publicaciones.totalHistograma}
            maximo={publicaciones.maxHistograma}
          />
        ) : (
          <DispersionScatter
            puntos={publicaciones.scatterData}
            leyenda={publicaciones.leyenda}
            muestreado={publicaciones.muestreado}
            totalVentana={publicaciones.totalVentana}
            sinImporte={publicaciones.sinImporte}
            ventana={publicaciones.ventana}
          />
        )}
      </div>
    </div>
  );
}
