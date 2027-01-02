"use client";

/**
 * Renovaciones — contratos que vencen a 3-24 meses, con el CTA de anticipar.
 *
 * Pestaña `?vista=renovaciones` de la Agenda: **qué contratos vencen, sean de
 * quien sean**, cuánto valen y qué probabilidad hay de que su adjudicatario los
 * pierda. El dataset no se recorta a tu organización; lo que ya te pide algo a
 * ti está en la otra pestaña, Pendiente.
 *
 * Los contratos que ganaste se trabajan en `Oportunidades → Contratos`, con el
 * botón de preparar la renovación. Aquí sólo se marcan («En tu cartera», «Anticipada») para saber cuáles ya son tuyos sin
 * abrir otra pantalla.
 *
 * `/renovaciones` y el enlace de cuando vivía en Mercado redirigen aquí con sus
 * filtros (`lib/space-views.ts`).
 *
 * Datos, corte y acciones viven en `_hooks/use-renovaciones.ts`; las piezas de
 * pantalla, en `_components/renovaciones/`. Aquí queda el reparto de la
 * pantalla, el selector de ventana y el error, que es el único estado que
 * sustituye a todo lo demás.
 */

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { PanelError } from "@/components/console/panel";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { HORIZONTES, useRenovaciones } from "../_hooks/use-renovaciones";
import { RenovacionesCartera } from "./renovaciones/renovaciones-cartera";
import { RenovacionesKpis } from "./renovaciones/renovaciones-kpis";
import { RenovacionesLista } from "./renovaciones/renovaciones-lista";
import { RenovacionesSegmento } from "./renovaciones/renovaciones-segmento";
import { TitularRenovaciones } from "./renovaciones/titular-renovaciones";

export default function RenovacionesView() {
  const renovaciones = useRenovaciones();
  const puedeEscribir = usePuedeEscribir();
  const siguiente = HORIZONTES[HORIZONTES.findIndex((h) => h.value === renovaciones.meses) + 1];

  if (renovaciones.error) {
    return (
      <div className="space-y-4">
        {/* Los filtros siguen a la vista: si es uno de ellos el que falla, se quita aquí. */}
        {renovaciones.segmento.hayFiltros && <RenovacionesSegmento segmento={renovaciones.segmento} />}
        <PanelError
          title="No se pudieron cargar las renovaciones"
          error={renovaciones.error}
          onRetry={renovaciones.recargar}
          height={320}
        />
      </div>
    );
  }

  // Con la ventana vacía, dos ceros y un ranking sin barras repetirían el titular.
  const hayVencimientos = renovaciones.totales?.contratos_venciendo !== 0;

  return (
    <div className="space-y-4">
      <TitularRenovaciones
        totales={renovaciones.totales}
        meses={renovaciones.meses}
        detalle={`Los tuyos se preparan desde Oportunidades › Contratos.${
          renovaciones.segmento.hayFiltros
            ? ""
            : " Filtra por tecnología, comunidad o importe para pedir un aviso cuando venza alguno."
        }`}
      >
        <Select value={renovaciones.meses} onValueChange={renovaciones.setMeses}>
          <SelectTrigger className="text-tf-meta h-8 w-[132px] flex-none md:h-7" aria-label="Horizonte de vencimiento">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {HORIZONTES.map((h) => (
              <SelectItem key={h.value} value={h.value}>
                {h.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </TitularRenovaciones>

      <RenovacionesSegmento segmento={renovaciones.segmento} />

      {hayVencimientos && <RenovacionesKpis totales={renovaciones.totales} />}

      <RenovacionesLista
        items={renovaciones.items}
        completa={renovaciones.completa}
        isLoading={renovaciones.isLoading}
        orden={renovaciones.orden}
        onOrden={renovaciones.setOrden}
        enProrroga={renovaciones.enProrroga}
        onEnProrroga={renovaciones.setEnProrroga}
        empresaSearch={renovaciones.empresaSearch}
        onEmpresaSearchChange={renovaciones.setEmpresaSearch}
        maxScore={renovaciones.maxScore}
        riesgoAlto={renovaciones.totales?.riesgo_alto}
        onQuitarFiltros={renovaciones.segmento.hayFiltros ? renovaciones.segmento.quitarTodo : undefined}
        ampliar={
          siguiente && {
            rotulo: siguiente.label,
            onAmpliar: () => renovaciones.setMeses(siguiente.value),
          }
        }
        onAnticipar={puedeEscribir ? (licitacionId) => void renovaciones.anticipar(licitacionId) : undefined}
        onAbrirDetalle={renovaciones.abrirDetalle}
      />

      {hayVencimientos && (
        <RenovacionesCartera
          meses={renovaciones.meses}
          topCartera={renovaciones.topCartera}
          isLoading={renovaciones.resumenLoading}
          error={renovaciones.resumenError}
          onRetry={renovaciones.recargarResumen}
        />
      )}
    </div>
  );
}
