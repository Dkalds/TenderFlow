"use client";

import dynamic from "next/dynamic";
import { CalendarClock, SlidersHorizontal } from "lucide-react";
import { iniciales } from "@/components/pursuits/pursuit-presenters";
import { Button } from "@/components/ui/button";
import { Pista } from "@/components/ui/pista";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useHidratado } from "@/hooks/use-hidratado";
import { useMiembrosActivos } from "@/hooks/use-miembros-activos";
import { usePursuitMetrics } from "@/hooks/use-pursuits";
import { cn } from "@/lib/utils";
import {
  cuantosFiltros,
  FILTROS_VACIOS,
  hayFiltros,
  TODOS_LOS_RESPONSABLES,
  type FiltrosTablero,
} from "../_lib/filtros-tablero";
import { ExportarCrm } from "./exportar-crm";

// Los filtros traen el `Select` de Radix y solo existen con la capa abierta:
// llegan al abrirla, y se adelantan al acercarse al botón.
const cargarFiltros = () => import("./tablero-filtros");
const adelantarFiltros = () => void cargarFiltros().catch(() => undefined);
const TableroFiltros = dynamic(() => cargarFiltros().then((modulo) => modulo.TableroFiltros), {
  ssr: false,
  loading: () => <p className="text-muted-foreground text-tf-meta px-2 py-3 text-center">Cargando…</p>,
});

// Ya esperaba a saber el rol para aparecer, así que puede llegar aparte.
const BotonImportarHistorico = dynamic(
  () => import("@/components/pursuits/importar-historico/boton").then((modulo) => modulo.BotonImportarHistorico),
  { ssr: false },
);

/** Con más personas, la fila de iniciales deja de reconocerse: el resto se elige en «Filtros». */
const TOPE_AVATARES = 4;
/** Sobre el marco el control activo es claro, como la pestaña activa. */
const ACTIVO = "border-transparent bg-rail-foreground text-rail hover:bg-rail-foreground hover:text-rail";

/**
 * Los controles de «En juego» en la cabecera: de quién y qué cierra pronto, a un
 * clic; lo demás, tras «Filtros». Sin ninguna oportunidad no hay qué filtrar ni
 * qué exportar. Lo dicen las métricas, que no llevan filtros; mientras no
 * lleguen, se ven.
 */
export function TableroAcciones({
  filtros,
  onCambiar,
}: {
  filtros: FiltrosTablero;
  onCambiar: (cambio: Partial<FiltrosTablero>) => void;
}) {
  const metrics = usePursuitMetrics();
  const hidratado = useHidratado();
  const miembros = useMiembrosActivos();
  const porEstado = hidratado ? metrics.data?.oportunidades_por_estado : undefined;
  if (porEstado?.length && porEstado.every((fila) => fila.n === 0) && !hayFiltros(filtros)) return null;
  const activos = cuantosFiltros(filtros);
  const pronto = filtros.plazo === "14d";

  return (
    <>
      {hidratado && miembros.length > 1 ? (
        <div role="group" aria-label="De quién" className="flex gap-1.5 max-lg:hidden">
          {miembros.slice(0, TOPE_AVATARES).map(({ id, nombre }) => {
            const puesto = filtros.responsable === id;
            return (
              <Pista key={id} contenido={nombre}>
                <button
                  type="button"
                  aria-pressed={puesto}
                  onClick={() => onCambiar({ responsable: puesto ? TODOS_LOS_RESPONSABLES : id })}
                  className={cn(
                    "tf-pressable text-tf-micro grid size-8 cursor-pointer place-items-center rounded-full font-semibold",
                    puesto ? "bg-rail-foreground text-rail" : "bg-accent text-accent-foreground hover:bg-primary-soft",
                  )}
                >
                  <span aria-hidden="true">{iniciales(nombre)}</span>
                  <span className="sr-only">{nombre}</span>
                </button>
              </Pista>
            );
          })}
        </div>
      ) : null}
      <Button
        type="button"
        variant="outline"
        size="sm"
        aria-pressed={pronto}
        onClick={() => onCambiar({ plazo: pronto ? FILTROS_VACIOS.plazo : "14d" })}
        className={cn("bg-transparent max-lg:hidden md:h-8", pronto && ACTIVO)}
      >
        <CalendarClock aria-hidden="true" />
        Próximos 14 días
      </Button>
      <Popover>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-search-opener=""
            onPointerEnter={adelantarFiltros}
            onFocus={adelantarFiltros}
            className={cn("diana-tactil bg-transparent md:h-8", activos > 0 && ACTIVO)}
          >
            <SlidersHorizontal aria-hidden="true" />
            <span className="max-sm:sr-only">Filtros</span>
            {activos ? (
              <>
                {" "}
                <span className="tf-tnum">{activos}</span>{" "}
                <span className="sr-only">{activos === 1 ? "activo" : "activos"}</span>
              </>
            ) : null}
          </Button>
        </PopoverTrigger>
        <PopoverContent align="end" aria-label="Filtros" className="w-80 max-w-[calc(100vw-2rem)] p-3">
          <TableroFiltros filtros={filtros} onCambiar={onCambiar} />
        </PopoverContent>
      </Popover>
      <BotonImportarHistorico soloIcono className="diana-tactil flex-none" />
      {/* F6.3 — el tablero entero como CSV para el CRM. */}
      <ExportarCrm />
    </>
  );
}
