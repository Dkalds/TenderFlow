"use client";

import { EnlaceIr } from "@/components/console/panel";
import { Kbd } from "@/components/ui/kbd";
import { useWithFilters } from "@/lib/filters";
import { cn } from "@/lib/utils";
import { RadarCalidad } from "./radar-calidad";

const SHORTCUTS = [
  { key: "J K", label: "navegar" },
  { key: "S", label: "seguir" },
  { key: "X", label: "descartar" },
  { key: "⏎", label: "abrir ficha" },
];

/** Pie de la consola: qué se está viendo y con qué teclas se recorre. */
export function RadarPie({ statusLine, ranking = true }: { statusLine: string; ranking?: boolean }) {
  const withFilters = useWithFilters();
  return (
    <div className="border-divider bg-card text-tf-micro text-muted-foreground flex h-[34px] min-w-0 flex-none items-center gap-3 border-t px-3 md:px-3.5">
      <span className={cn("tf-tnum", ranking ? "flex-none" : "truncate")}>{statusLine}</span>
      {/* Qué lista es: el top del ranking (`limit=24`), no todas las abiertas.
          «Hasta»: el ámbito puede dejar menos, y decir «las 24» sobre 4 filas
          era falso. En Próximas no aplica: es otra bandeja, sin score. */}
      {ranking && (
        <>
          <span className="hidden min-w-0 truncate lg:inline">Hasta 24 abiertas, las mejor puntuadas</span>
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
      {SHORTCUTS.map((shortcut) => (
        <span key={shortcut.key} className="hidden flex-none items-center gap-1.5 whitespace-nowrap md:inline-flex">
          <Kbd>{shortcut.key}</Kbd>
          {shortcut.label}
        </span>
      ))}
    </div>
  );
}
