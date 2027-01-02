"use client";

/*
 * Las pestañas con panel, en un módulo aparte de `panel.tsx` por el mismo motivo
 * que `aviso.tsx`: casi ninguna pantalla las usa al entrar. `panel.tsx` no las
 * reexporta, porque entonces las cargarían todas.
 */
import * as React from "react";
import { cn } from "@/lib/utils";
import { clasePestana, claseContador, useTeclasPestanas } from "./pestanas";

/** Los ids que unen una pestaña con su panel (`aria-controls`/`aria-labelledby`). */
function idsDePestana(idBase: string, key: string) {
  return { tab: `${idBase}-tab-${key}`, panel: `${idBase}-panel-${key}` };
}

/**
 * Los atributos del panel de la pestaña activa, cuando `PanelTabs` recibe
 * `idBase`: el lector de pantalla anuncia de qué pestaña es el contenido y
 * `aria-controls` tiene adónde apuntar.
 */
export function panelDePestana(idBase: string, key: string) {
  const ids = idsDePestana(idBase, key);
  return { role: "tabpanel", id: ids.panel, "aria-labelledby": ids.tab, tabIndex: 0 } as const;
}

/**
 * Cortes de un panel: las pestañas que sustituyen a apilar nueve gráficos uno
 * debajo de otro. Mismo gesto que el conmutador de vistas del espacio, un nivel
 * más abajo.
 *
 * Teclado del patrón de pestañas de WAI-ARIA: solo la activa está en el orden
 * de tabulación, y las flechas, Inicio y Fin mueven entre ellas y la activan.
 */
export function PanelTabs<T extends string>({
  tabs,
  value,
  onChange,
  label,
  idBase,
  className,
  clase = clasePestana,
}: {
  tabs: { key: T; label: string; badge?: React.ReactNode }[];
  value: T;
  onChange: (next: T) => void;
  label: string;
  /** Con él, cada pestaña apunta a su panel (`panelDePestana`). */
  idBase?: string;
  className?: string;
  /** La piel de cada pestaña: `claseVistaMarco` en una cabecera sobre el marco. */
  clase?: (on: boolean) => string;
}) {
  const claves = React.useMemo(() => tabs.map((tab) => tab.key), [tabs]);
  const { ref, onKeyDown } = useTeclasPestanas(claves, value, onChange);

  return (
    <div
      ref={ref}
      role="tablist"
      aria-label={label}
      className={cn("border-divider flex flex-wrap items-center gap-0.5 border-b pb-2", className)}
    >
      {tabs.map((tab) => {
        const on = tab.key === value;
        const ids = idBase ? idsDePestana(idBase, tab.key) : null;
        return (
          <button
            key={tab.key}
            type="button"
            role="tab"
            id={ids?.tab}
            // Solo la activa: las otras no tienen panel montado, y un
            // `aria-controls` que apunta a un id inexistente es un error.
            aria-controls={on ? ids?.panel : undefined}
            aria-selected={on}
            tabIndex={on ? 0 : -1}
            onKeyDown={onKeyDown}
            onClick={() => onChange(tab.key)}
            className={clase(on)}
          >
            {tab.label}
            {/* El espacio separa etiqueta y recuento en el nombre accesible
                («Cola 3», no «Cola3»); en un flex no ocupa sitio. */}
            {tab.badge != null && (
              <>
                {" "}
                <span className={claseContador(on)}>{tab.badge}</span>
              </>
            )}
          </button>
        );
      })}
    </div>
  );
}
