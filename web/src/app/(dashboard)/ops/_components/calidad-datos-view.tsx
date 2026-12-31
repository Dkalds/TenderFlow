"use client";

/**
 * Datos — completitud y consistencia del dato que entra.
 *
 * El módulo conserva el nombre de la ruta que absorbió (`/calidad-datos`
 * redirige a `?vista=calidad`); la pestaña se llama «Datos».
 *
 * Aquí queda el orden de la pantalla. La llamada y sus derivaciones están en
 * `_hooks/use-calidad-datos.ts`, las reglas de abstención —qué se pinta y qué
 * no cuando el backend no mide— en `calidad-datos/quality-data.ts`, y cada
 * bloque en su fichero de `calidad-datos/`.
 *
 * Lo que ya no está, y por qué:
 *
 * - La tira de cuatro cifras de cabecera. Dos («Cobertura de NIF» y «de módulo
 *   SAP») no las mide el backend y salían siempre «sin medir»; las otras dos
 *   —registros totales y frescura— se repetían más abajo.
 * - La cola de errores y la frescura de la ingesta: están en la tira de salud,
 *   encima de todas las vistas, y la cola se trabaja en Ejecuciones.
 * - «Resumen de la ingesta», que era el total de registros otra vez: ahora va
 *   en el pie del gráfico de completitud, que es de lo que es denominador.
 *
 * Lo que se añadió: las dos colas de revisión del dato (duplicados y órganos),
 * que se resuelven solas y aquí se corrigen, y la auditoría de verdad
 * del dato, que solo llegaba por correo. Cada una trae su propia consulta y
 * no depende de `/analytics/quality`: si esa cae, se pueden seguir decidiendo.
 *
 * Encima de todo va el buscador de un expediente concreto: no es una medición,
 * es la herramienta con la que se atiende un «esto no aparece».
 *
 * El orden es el del trabajo: primero si las fuentes llegan, luego lo que
 * espera a una persona (las dos colas y lo que han reportado los usuarios) y
 * después lo que solo se consulta. Las colas estaban al final, bajo cuatro
 * bloques de medición, y para vaciarlas había que saber que existían.
 */

import { PanelError } from "@/components/console/panel";
import { CalibracionBajaBlock } from "@/components/calibracion-baja";
import { SourceFreshnessPanel } from "@/components/source-freshness-panel";
import { useCalidadDatos } from "../_hooks/use-calidad-datos";
import { CompletitudCard } from "./calidad-datos/completitud-card";
import { DiagnosticoExpedienteCard } from "./calidad-datos/diagnostico-expediente-card";
import { FormatoFechaCard } from "./calidad-datos/formato-fecha-card";
import { ReportesCard } from "./calidad-datos/reportes-card";
import { RevisionDuplicadosCard } from "./calidad-datos/revision-duplicados-card";
import { RevisionOrganosCard } from "./calidad-datos/revision-organos-card";
import { TendenciaCompletitudCard } from "./calidad-datos/tendencia-completitud-card";
import { VerdadDominioCard } from "./calidad-datos/verdad-dominio-card";

export default function CalidadDatosView() {
  const { data, isLoading, error, refetch, chartData, fechasNoIso } = useCalidadDatos();

  return (
    <div className="space-y-6">
      <h2 className="sr-only">Datos</h2>

      <DiagnosticoExpedienteCard />

      <SourceFreshnessPanel />

      <RevisionDuplicadosCard pendientes={data?.duplicados_pendientes} />

      <RevisionOrganosCard />

      <ReportesCard />

      {/* Con la consulta caída, los paneles de calidad no se pintan: sus ceros
          por defecto afirmarían algo que nadie midió. */}
      {error ? (
        <PanelError title="No se pudieron cargar las métricas de calidad" error={error} onRetry={refetch} />
      ) : (
        <>
          <CompletitudCard data={chartData} totalRecords={data?.total_records} isLoading={isLoading} />

          <TendenciaCompletitudCard serie={data?.tendencia_completitud} isLoading={isLoading} />

          <FormatoFechaCard pctIso={data?.pct_fecha_iso} fechasNoIso={fechasNoIso} isLoading={isLoading} />
        </>
      )}

      <VerdadDominioCard />

      {/* Calibración del modelo de baja — closed loop predicción vs. realidad */}
      <CalibracionBajaBlock />
    </div>
  );
}
