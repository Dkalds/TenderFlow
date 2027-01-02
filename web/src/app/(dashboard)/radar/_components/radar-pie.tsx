"use client";

import { EnlaceIr } from "@/components/console/panel";
import { Kbd } from "@/components/ui/kbd";
import { useWithFilters } from "@/lib/filters";
import { cn, formatNumber } from "@/lib/utils";
import { RadarCalidad } from "./radar-calidad";
import type { RadarConsola } from "../_hooks/use-radar-consola";

const SHORTCUTS = [
  { key: "J K", label: "navegar" },
  { key: "S", label: "seguir" },
  { key: "X", label: "descartar" },
  { key: "⏎", label: "ver ficha" },
];

function lineaDeEstado({ segment, proximas, subcontratas, isLoading, error, rows }: RadarConsola): string {
  if (segment === "proximas") {
    if (proximas.error) return "No se pudo cargar";
    return proximas.total == null
      ? "Cargando próximas…"
      : `${formatNumber(proximas.total)} anunciadas · ${proximas.conFechaPrevista ?? 0} con fecha prevista`;
  }
  if (segment === "subcontratas") {
    if (subcontratas.error) return "No se pudo cargar";
    const total = subcontratas.data?.total;
    return total == null
      ? "Cargando subcontratas…"
      : `${formatNumber(total)} ${total === 1 ? "contrato" : "contratos"}`;
  }
  if (isLoading) return "Cargando ámbito…";
  return error ? "No se pudo cargar" : `${formatNumber(rows.length)} ${rows.length === 1 ? "fila" : "filas"}`;
}

/** Pie de la consola: qué se está viendo y con qué teclas se recorre. */
export function RadarPie({
  consola,
  ranking = true,
  soloLee = false,
  alcance,
}: {
  consola: RadarConsola;
  ranking?: boolean;
  /** Con el rol de solo lectura no se descarta. */
  soloLee?: boolean;
  /** En las bandejas del ranking: cuántas hay, cuántas han llegado y qué lista es. */
  alcance?: { total: number; cargadas: number; deMisAlertas: boolean; paraTi: boolean; conOportunidad: boolean };
}) {
  const withFilters = useWithFilters();
  return (
    <div className="border-divider bg-card text-tf-micro text-muted-foreground flex h-[34px] min-w-0 flex-none items-center gap-3 border-t px-3 md:px-3.5">
      <span className={cn("tf-tnum", ranking ? "flex-none" : "truncate")}>{lineaDeEstado(consola)}</span>
      {/* Qué lista es: el principio del ranking o todo él. «Siguiendo» y
          «Descartadas» se cargan por id y Próximas no tiene score: ahí no aplica. */}
      {ranking && (
        <>
          {alcance && (
            <span className="hidden min-w-0 truncate lg:inline">
              {alcance.total > alcance.cargadas
                ? `Las ${formatNumber(alcance.cargadas)} mejores de ${formatNumber(alcance.total)}`
                : alcance.deMisAlertas
                  ? `Todas las de tus alertas${alcance.paraTi ? " que son para ti" : ""}`
                  : alcance.paraTi
                    ? "Todas las que son para ti"
                    : alcance.conOportunidad
                      ? "El ranking entero, sin las descartadas"
                      : "Todas las que quedan por revisar"}
            </span>
          )}
          <EnlaceIr
            href={withFilters("/detalle")}
            className="text-tf-micro hidden flex-none whitespace-nowrap lg:inline-flex"
          >
            Todas en Licitaciones
          </EnlaceIr>
          <RadarCalidad />
        </>
      )}
      <div className="flex-1" />
      {/* En Próximas no hay fila seleccionada: ninguna de estas teclas hace nada. */}
      {ranking &&
        SHORTCUTS.filter(({ key }) => !(soloLee && key === "X")).map((shortcut) => (
          <span key={shortcut.key} className="hidden flex-none items-center gap-1.5 whitespace-nowrap md:inline-flex">
            <Kbd>{shortcut.key}</Kbd>
            {shortcut.label}
          </span>
        ))}
    </div>
  );
}
