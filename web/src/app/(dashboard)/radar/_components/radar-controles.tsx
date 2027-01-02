"use client";

import * as React from "react";
import { ArrowDownWideNarrow, ChevronDown } from "lucide-react";
import { ROTULO_DATO } from "@/components/console/panel";
import { claseContador, claseVista } from "@/components/console/pestanas";
import { FiltroEtiquetaSelect } from "@/components/etiquetas/filtro-etiqueta";
import { Button } from "@/components/ui/button";
import { CONSOLE_SPACES } from "@/lib/console-spaces";
import { cn } from "@/lib/utils";
import { SEGMENTS, SORTS, type SegmentKey, type SortKey } from "../_hooks/use-radar-consola";

const ESPACIO = CONSOLE_SPACES.find((espacio) => espacio.key === "radar");

/**
 * Cabecera de la consola: título y filtros arriba, bandejas y orden debajo. La
 * jerarquía es la de `SpaceShell`; no lo usa porque sus vistas son rutas y las
 * bandejas no, y porque aquí el filete de abajo es el borde de la tabla.
 *
 * Si no caben, los filtros saltan enteros a su línea en vez de pintarse encima
 * del inspector. `data-slot="radar-controles"` es el ancla del E2E que lo mide.
 *
 * Bandejas con `aria-pressed` y no pestañas de WAI-ARIA: no hay un panel por
 * opción, cambia la lista que ya está debajo.
 *
 * El orden **sólo aplica a las bandejas puntuadas**. «Próximas» y «Subcontratas» no
 * tienen score ni plazo y las ordena el servidor por fecha: ofrecer ahí un criterio
 * que no cambia nada es peor que no ofrecerlo.
 */
export function RadarControles({
  segment,
  onSegment,
  counts,
  recortadas,
  sort,
  onSort,
  hayCambios,
  dismissedCount,
  onRestoreAll,
  etiqueta,
  onEtiqueta,
  soloElegibles = false,
  onSoloElegibles,
  deMisAlertas = false,
  onDeMisAlertas,
  paraTi = false,
  onParaTi,
  ambitoEquipo,
}: {
  segment: SegmentKey;
  onSegment: (segment: SegmentKey) => void;
  /** `null` = todavía no se sabe; se pinta «—» y no un cero que afirma. */
  counts: Record<SegmentKey, number | null>;
  /** Las bandejas con más señales que las cargadas: cuentan «24+». */
  recortadas?: Partial<Record<SegmentKey, boolean>>;
  sort: SortKey;
  onSort: (sort: SortKey) => void;
  /** Una descartada cambió en lo que se pidió vigilar: se marca en su bandeja. */
  hayCambios?: boolean;
  dismissedCount: number;
  onRestoreAll: () => void;
  /** F1.6 — filtro por etiqueta; sin etiquetas en la organización no se pinta. */
  etiqueta?: string;
  onEtiqueta?: (etiqueta: string) => void;
  soloElegibles?: boolean;
  onSoloElegibles?: (valor: boolean) => void;
  deMisAlertas?: boolean;
  onDeMisAlertas?: (valor: boolean) => void;
  /** Solo lo que encaja con «Qué busco» de Mi perfil. */
  paraTi?: boolean;
  onParaTi?: (valor: boolean) => void;
  /** A qué acota la organización la lista que se ve: ocupa el sitio de la descripción. */
  ambitoEquipo?: string | null;
}) {
  const conOrden = segment !== "proximas" && segment !== "subcontratas";
  // «Siguiendo» y «Descartadas» se cargan por id: ahí el filtro no recortaría nada.
  const delRanking = segment === "bandeja" || segment === "todas";
  const filaBandejas = React.useRef<HTMLDivElement>(null);
  React.useEffect(() => {
    filaBandejas.current
      ?.querySelector<HTMLElement>('[aria-pressed="true"]')
      ?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [segment]);

  return (
    <header data-slot="radar-controles" className="border-divider flex-none border-b">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-2 px-4 pt-3 pb-1 md:gap-x-4 md:px-3.5 md:pt-4 md:pb-2 [@media(max-height:42rem)]:pt-2 [@media(max-height:42rem)]:pb-0">
        {/* El mínimo es lo que ocupa el nombre: sin él se recortaba antes de saltar los filtros. */}
        <div className="min-w-16 flex-1 md:min-w-0 md:basis-64">
          <h1 className="font-display text-tf-title md:text-tf-display [@media(max-height:42rem)]:text-tf-title truncate font-semibold">
            {ESPACIO?.label}
          </h1>
          <p className="text-tf-body text-muted-foreground hidden truncate md:block [@media(max-height:42rem)]:hidden">
            {ambitoEquipo ? `Tu equipo acota el Radar: ${ambitoEquipo}.` : ESPACIO?.description}
          </p>
        </div>

        <div className="flex min-w-0 flex-wrap items-center gap-1 md:gap-1.5">
          {delRanking && onParaTi && (
            <Button
              type="button"
              variant={paraTi ? "tinted" : "outline"}
              size="sm"
              aria-pressed={paraTi}
              onClick={() => onParaTi(!paraTi)}
              className="flex-none"
            >
              Para ti
            </Button>
          )}
          {delRanking && onDeMisAlertas && (
            <Button
              type="button"
              variant={deMisAlertas ? "tinted" : "outline"}
              size="sm"
              aria-pressed={deMisAlertas}
              onClick={() => onDeMisAlertas(!deMisAlertas)}
              className="flex-none"
            >
              De mis alertas
            </Button>
          )}
          {conOrden && onSoloElegibles && (
            <Button
              type="button"
              variant={soloElegibles ? "tinted" : "outline"}
              size="sm"
              aria-pressed={soloElegibles}
              onClick={() => onSoloElegibles(!soloElegibles)}
              className="flex-none"
            >
              Solo elegibles
            </Button>
          )}
          {dismissedCount > 0 && (
            <Button type="button" variant="outline" size="sm" onClick={onRestoreAll} className="flex-none">
              Restaurar {dismissedCount} descartada{dismissedCount === 1 ? "" : "s"}
            </Button>
          )}
          {conOrden && etiqueta != null && onEtiqueta && (
            // Filtra las señales que ya están en pantalla: el ranking no admite etiqueta.
            <FiltroEtiquetaSelect
              value={etiqueta}
              onChange={onEtiqueta}
              alcance="en las señales cargadas"
              className="h-8 w-40 flex-none md:h-7"
            />
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 pr-4 md:pr-3.5">
        {/* Si no caben, se desplazan ellas y no la cabecera, con la activa traída a la vista. */}
        <div
          ref={filaBandejas}
          role="group"
          aria-label="Bandejas"
          className="max-md:desvanecer-derecha -mb-px flex min-w-0 flex-1 [scrollbar-width:none] gap-1 overflow-x-auto px-1 max-md:pr-8 md:px-0.5 [&::-webkit-scrollbar]:hidden"
        >
          {SEGMENTS.map((item) => {
            const on = item.key === segment;
            const cuenta = counts[item.key];
            return (
              <button
                key={item.key}
                type="button"
                aria-pressed={on}
                onClick={() => onSegment(item.key)}
                className={claseVista(on)}
              >
                {item.label}
                {hayCambios && item.key === "descartadas" && (
                  <>
                    <span className="bg-warning size-1.5 rounded-full" aria-hidden="true" />
                    <span className="sr-only"> con cambios por revisar</span>
                  </>
                )}{" "}
                {/* Una bandeja vacía no pide atención: su cero va sin caja. */}
                <span className={cn(claseContador(on), !cuenta && "text-muted-foreground bg-transparent px-0")}>
                  {cuenta ?? "—"}
                  {!!cuenta && recortadas?.[item.key] && "+"}
                </span>
              </button>
            );
          })}
        </div>

        {conOrden ? (
          // `select` nativo: el de Radix no viaja en la primera carga de esta ruta.
          // En móvil se queda en el icono, con el `select` transparente encima: su texto le quitaba el sitio a las bandejas.
          <label className="max-md:border-input max-md:bg-card max-md:has-focus-visible:ring-ring relative flex flex-none items-center gap-1.5 max-md:size-9 max-md:justify-center max-md:rounded-md max-md:border max-md:has-focus-visible:ring-2">
            <ArrowDownWideNarrow className="h-4 w-4 md:hidden" aria-hidden="true" />
            <span className={cn(ROTULO_DATO, "max-md:sr-only")}>Orden</span>
            <select
              value={sort}
              onChange={(event) => onSort(event.target.value as SortKey)}
              // `text-campo` en móvil: por debajo de 16 px iOS hace zoom al enfocarlo.
              className="border-input bg-card text-campo md:text-tf-meta cursor-pointer appearance-none rounded-md border font-medium max-md:absolute max-md:inset-0 max-md:opacity-0 md:h-7 md:pr-6 md:pl-2"
            >
              {SORTS.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label}
                </option>
              ))}
            </select>
            <ChevronDown
              className="text-muted-foreground pointer-events-none absolute right-1.5 h-3.5 w-3.5 max-md:hidden"
              aria-hidden="true"
            />
          </label>
        ) : (
          <span className={cn(ROTULO_DATO, "flex-none")}>
            Orden: {segment === "proximas" ? "fecha prevista" : "más recientes"}
          </span>
        )}
      </div>
    </header>
  );
}
