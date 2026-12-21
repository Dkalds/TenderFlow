"use client";

/**
 * Cabecera de Órganos: el titular de dato, el conmutador de medida, el buscador
 * y la exportación de la sección.
 *
 * El titular es la conclusión, no un rótulo: «10 órganos concentran el 62 % de
 * las 1.284 licitaciones del ámbito». Las dos cifras son de la API —la
 * concentración viene con el ranking y el total con el recuento del ámbito—;
 * mientras falte alguna, el titular se queda en la pregunta de la vista.
 */

import { Search } from "lucide-react";

import { Segmented } from "@/components/console/panel";
import { ExportPopover } from "@/components/export-popover";
import { SearchAutocomplete } from "@/components/ui/search-autocomplete";
import { formatCurrency, formatNumber, formatPercent } from "@/lib/utils";

import type { MetricaOrganos } from "../_hooks/use-organos-view";
import { Dato, TitularVista } from "./titular-vista";

export const OPCIONES_METRICA: { value: MetricaOrganos; label: string }[] = [
  { value: "count", label: "Licitaciones" },
  { value: "importe", label: "Importe" },
];

export function OrganosCabecera({
  concentracionTop10,
  totalLicitaciones,
  totalOrganos,
  importeTotal,
  metrica,
  onMetricaChange,
  filter,
  onFilterChange,
  sugerencias,
  isLoading,
}: {
  concentracionTop10: number | null;
  totalLicitaciones: number | null;
  totalOrganos: number | null;
  importeTotal: number | null;
  metrica: MetricaOrganos;
  onMetricaChange: (metrica: MetricaOrganos) => void;
  filter: string;
  onFilterChange: (filter: string) => void;
  sugerencias: string[];
  isLoading: boolean;
}) {
  const conTitular = !isLoading && concentracionTop10 != null && totalLicitaciones != null;
  const piezas = [
    totalOrganos != null ? `${formatNumber(totalOrganos)} órganos de contratación` : null,
    importeTotal != null ? `${formatCurrency(importeTotal)} licitados` : null,
  ].filter((pieza): pieza is string => pieza != null);

  return (
    <TitularVista
      nombre="Órganos"
      titular={
        conTitular ? (
          <>
            10 órganos concentran el <Dato>{formatPercent(concentracionTop10, 0)}</Dato> de las{" "}
            <span className="tf-tnum">{formatNumber(totalLicitaciones)}</span> licitaciones del ámbito
          </>
        ) : null
      }
      pregunta="Quién compra en el ámbito actual"
      detalle={`${
        piezas.length > 0 ? `${piezas.join(" · ")}. ` : ""
      }Pulsa un órgano en el mapa o en el ranking para abrir su perfil.`}
    >
        <Segmented
          value={metrica}
          onChange={onMetricaChange}
          options={OPCIONES_METRICA}
          aria-label="Medir por"
        />
        <SearchAutocomplete
          className="w-64 max-w-full"
          aria-label="Buscar órgano o comunidad autónoma"
          placeholder="Buscar órgano o CCAA…"
          value={filter}
          onChange={onFilterChange}
          suggestions={sugerencias}
          leftIcon={<Search className="h-4 w-4" aria-hidden="true" />}
          inputClassName="pl-9"
        />
        {/* Con la búsqueda: si la tabla enseña un órgano, el fichero también. */}
        <ExportPopover
          extraParams={filter.trim() ? { recurso: "organos", organo_q: filter.trim() } : { recurso: "organos" }}
          label="Exportar órganos"
        />
    </TitularVista>
  );
}
