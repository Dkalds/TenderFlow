"use client";

/**
 * Vista compartida por la ruta `/calendario` y por `?vista=calendario` del
 * espacio Mercado. Ver la nota en `tendencias-view.tsx` sobre por qué el cuerpo
 * no vive en el `page.tsx` de la ruta.
 *
 * La vista principal es la de **vencimientos** (qué cierra y cuándo, RFC
 * ux-calendario #2-#4); la de publicaciones se conserva como conmutador.
 */

import { ChevronLeft, ChevronRight } from "lucide-react";

import { PanelError, Segmented } from "@/components/console/panel";
import { Button } from "@/components/ui/button";

import { useCalendarioView, type CalendarioModo } from "../_hooks/use-calendario-view";
import { CalendarioDiaSemana, CalendarioMensual } from "./calendario-graficos";
import { CalendarioHeatmap } from "./calendario-heatmap";
import { CalendarioVencimientosKpis, EnlaceSieteDias, ProximosSieteDias } from "./calendario-vencimientos-kpis";
import { TitularVista } from "./titular-vista";
import { titularVencimientos } from "./titulares";

const MODOS: { value: CalendarioModo; label: string }[] = [
  { value: "vencimientos", label: "Vencimientos" },
  { value: "publicaciones", label: "Publicaciones" },
];

export default function CalendarioView() {
  const {
    modo,
    setModo,
    weeks,
    months,
    proximos7,
    monthlyData,
    dowData,
    availableYears,
    selectedYear,
    setSelectedYear,
    vencimientos,
    isLoading,
    error,
    refetch,
  } = useCalendarioView();

  if (error) {
    return <PanelError title="No se pudo cargar el calendario" error={error} onRetry={refetch} />;
  }

  const esVencimientos = modo === "vencimientos";
  const primerAnio = availableYears[0];
  const ultimoAnio = availableYears[availableYears.length - 1];

  return (
    <div className="space-y-4">
      <TitularVista
        titular={esVencimientos && !isLoading ? titularVencimientos(vencimientos?.kpis.vencen_7d) : null}
        pregunta={
          esVencimientos ? "Qué licitaciones cierran su plazo, y cuándo" : "Cuántas licitaciones se publican cada día"
        }
        detalle={esVencimientos && !isLoading ? <EnlaceSieteDias kpis={vencimientos?.kpis} /> : undefined}
      >
        <div className="flex flex-wrap items-center gap-3">
          {/* Conmutador de métrica. `aria-pressed` porque son dos botones de
              estado, no navegación: el lector anuncia cuál está activo. */}
          <Segmented value={modo} onChange={setModo} options={MODOS} aria-label="Métrica del calendario" />

          {/* Selector de año. Los dos botones son icon-only: el SVG de lucide no
              aporta texto, así que sin `aria-label` el lector anuncia «botón» a
              secas y no hay forma de saber cuál avanza y cuál retrocede (WCAG
              4.1.2). El icono se marca `aria-hidden` para que no compita con la
              etiqueta. El año visible no sirve de nombre: vive fuera del botón. */}
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="icon-sm"
              aria-label="Año anterior"
              onClick={() => setSelectedYear((y) => Math.max(primerAnio, y - 1))}
              disabled={selectedYear <= primerAnio}
            >
              <ChevronLeft aria-hidden="true" />
            </Button>
            <span className="text-tf-body px-2 font-medium">{selectedYear}</span>
            <Button
              variant="outline"
              size="icon-sm"
              aria-label="Año siguiente"
              onClick={() => setSelectedYear((y) => Math.min(ultimoAnio, y + 1))}
              disabled={selectedYear >= ultimoAnio}
            >
              <ChevronRight aria-hidden="true" />
            </Button>
          </div>
        </div>
      </TitularVista>

      {esVencimientos && <CalendarioVencimientosKpis data={vencimientos} isLoading={isLoading} />}

      <CalendarioHeatmap weeks={weeks} months={months} selectedYear={selectedYear} modo={modo} isLoading={isLoading}>
        {esVencimientos && <ProximosSieteDias dias={proximos7} />}
      </CalendarioHeatmap>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <CalendarioMensual
          data={monthlyData}
          selectedYear={selectedYear}
          etiqueta={esVencimientos ? "Cierres" : "Publicaciones"}
          isLoading={isLoading}
        />
        <CalendarioDiaSemana data={dowData} selectedYear={selectedYear} isLoading={isLoading} />
      </div>
    </div>
  );
}
