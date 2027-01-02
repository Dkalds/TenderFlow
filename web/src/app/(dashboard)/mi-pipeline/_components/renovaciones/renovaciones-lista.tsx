"use client";

import * as React from "react";
import { Search } from "lucide-react";
import { TableVirtuoso, type TableComponents } from "react-virtuoso";
import { Panel, PanelEmpty, PanelLoading, PanelTitle, Segmented } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { TableBody, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn, formatNumber } from "@/lib/utils";
import { TOP_OPORTUNIDADES, type OrdenRenovaciones, type RenovacionRow } from "../../_hooks/use-renovaciones";
import { CeldasRenovacion } from "./renovaciones-fila";

/** Alto de la tabla virtualizada, compartido con el esqueleto. */
const ALTO = 560;

/** Cómo se dice cada orden, y qué filas se sirven cuando no caben todas. */
const ORDEN: Record<OrdenRenovaciones, { primeros: string; como: string }> = {
  score: {
    primeros: `Los ${formatNumber(TOP_OPORTUNIDADES)} contratos más accionables de la ventana`,
    como: "ordenados por riesgo × importe × urgencia",
  },
  concurso: {
    primeros: `Los ${formatNumber(TOP_OPORTUNIDADES)} contratos con el nuevo concurso más cerca`,
    como: "primero los concursos ya abiertos y luego por cuándo se espera cada uno",
  },
};

interface RenovacionesRowContext {
  onRowActivate: (licitacionId: string) => void;
}

/**
 * Up to 1000 rows (`limit=1000`) previously rendered fully into the DOM
 * inside a `max-h-[560px] overflow-auto` div. `TableVirtuoso` composes with the existing
 * `ui/table.tsx` primitives via its `components` map — `Table` is written
 * inline (no wrapping div: Virtuoso's own Scroller owns the single
 * scrollable container) and `TableRow` reads the row's `item` from context
 * to wire the same click/keydown-to-navigate behavior the plain `<tr>` had.
 * Defined at module scope (not per-render) per Virtuoso's own guidance —
 * per-render data (the navigate callback) is passed via `context` instead.
 */
function VirtuosoTable(props: React.ComponentProps<"table">) {
  return <table {...props} className="text-tf-body w-full caption-bottom" />;
}

function VirtuosoTableRow({
  item,
  context,
  ...props
}: React.ComponentProps<"tr"> & { item: RenovacionRow; context?: RenovacionesRowContext }) {
  return (
    <TableRow
      {...props}
      tabIndex={0}
      className="cursor-pointer"
      onClick={() => context?.onRowActivate(item.licitacion_id)}
      onKeyDown={(e) => {
        // Intro sobre un control de la fila es del control, no de la fila.
        if (e.target !== e.currentTarget) return;
        if (e.key === "Enter" || e.key === " ") context?.onRowActivate(item.licitacion_id);
      }}
    />
  );
}

function VirtuosoTableHead({
  className,
  context: _context,
  ...props
}: React.ComponentProps<"thead"> & { context?: RenovacionesRowContext }) {
  // React 19: `ref` llega como prop y viaja en `props` hasta el `<thead>`, que
  // Virtuoso necesita para medir la cabecera fija. `context` también llega
  // (Virtuoso se lo pasa a todo componente propio) y no debe acabar en el DOM.
  return <TableHeader {...props} className={cn("bg-card", className)} />;
}

const renovacionesTableComponents: TableComponents<RenovacionRow, RenovacionesRowContext> = {
  Table: VirtuosoTable,
  TableHead: VirtuosoTableHead,
  TableBody,
  TableRow: VirtuosoTableRow,
};

/**
 * Tabla de contratos que vencen, con su caja de búsqueda.
 *
 * La cabecera declara el universo de lo que se está mirando —top N
 * ordenado en el servidor sobre el dataset completo— porque sin
 * eso la tabla se leería como «todos los contratos que vencen», que es otra
 * cosa. Cuando hay filtro escrito, además dice cuántas filas casan.
 *
 * La búsqueda filtra **las filas ya servidas**, no vuelve a preguntar: por eso
 * el recuento se enuncia contra el top y no como un total de la ventana.
 */
export function RenovacionesLista({
  items,
  completa,
  isLoading,
  orden,
  onOrden,
  enProrroga,
  onEnProrroga,
  empresaSearch,
  onEmpresaSearchChange,
  maxScore,
  riesgoAlto,
  onQuitarFiltros,
  ampliar,
  onAnticipar,
  onAbrirDetalle,
}: {
  items: RenovacionRow[];
  /** El servidor sirvió menos filas que el tope: no queda ninguna fuera. */
  completa: boolean;
  isLoading: boolean;
  orden: OrdenRenovaciones;
  onOrden: (orden: OrdenRenovaciones) => void;
  /** Si entran los que ya acabaron y pueden estar en prórroga. */
  enProrroga: boolean;
  onEnProrroga: (incluir: boolean) => void;
  empresaSearch: string;
  onEmpresaSearchChange: (valor: string) => void;
  maxScore: number;
  riesgoAlto: number | undefined;
  /** Ausente si no hay segmento: el vacío es entonces el de toda la ventana. */
  onQuitarFiltros?: () => void;
  /** El siguiente horizonte; ausente en el más largo. */
  ampliar?: { rotulo: string; onAmpliar: () => void };
  /** Ausente con el rol de solo lectura. */
  onAnticipar?: (licitacionId: string) => void;
  onAbrirDetalle: (licitacionId: string) => void;
}) {
  const casillaId = React.useId();
  // Sin contratos no hay tabla que buscar ni que ordenar: solo el siguiente paso.
  if (!isLoading && items.length === 0 && !empresaSearch) {
    return (
      <Panel>
        <PanelEmpty
          size="pagina"
          title={
            onQuitarFiltros
              ? "Ningún contrato de este segmento vence en esta ventana"
              : ampliar
                ? "Mira más lejos para encontrar los próximos"
                : "Aún no hay contratos con fin a la vista"
          }
          hint="Aquí entra cada contrato adjudicado cuando le queda menos plazo que el horizonte elegido."
          action={
            <div className="flex flex-wrap gap-2">
              {ampliar && (
                <Button type="button" onClick={ampliar.onAmpliar}>
                  Ampliar a {ampliar.rotulo}
                </Button>
              )}
              {!enProrroga && (
                <Button type="button" variant="outline" onClick={() => onEnProrroga(true)}>
                  Ver los que están en prórroga
                </Button>
              )}
              {onQuitarFiltros && (
                <Button type="button" variant="outline" onClick={onQuitarFiltros}>
                  Quitar los filtros
                </Button>
              )}
            </div>
          }
        />
      </Panel>
    );
  }

  return (
    <Panel>
      <PanelTitle
        title="Contratos que vencen"
        // El `hint` del primitivo se trunca, así que aquí sólo va el recuento
        // del filtro: la declaración del universo va debajo, entera y sin
        // recortar, porque es lo que impide leer la tabla como «todos los
        // contratos que vencen».
        hint={empresaSearch ? `${formatNumber(items.length)} coinciden con el filtro` : undefined}
        actions={
          // El foco se ve en el contenedor, con el anillo de `Input`; el input
          // quita el contorno global (`!`: esa regla va sin capa y gana a
          // cualquier utilidad) para no pintar dos marcas.
          <div className="border-input bg-card focus-within:border-ring focus-within:ring-ring flex h-8 w-56 items-center gap-1.5 rounded-md border px-2 transition-colors focus-within:ring-1 md:h-7">
            <Search className="text-muted-foreground h-3.5 w-3.5 flex-none" aria-hidden="true" />
            <input
              type="search"
              data-search-input
              value={empresaSearch}
              onChange={(e) => onEmpresaSearchChange(e.target.value)}
              placeholder="Empresa, órgano o título…"
              aria-label="Filtrar los contratos servidos por empresa, órgano o título"
              className="text-tf-meta text-foreground placeholder:text-muted-foreground h-6 min-w-0 flex-1 border-0 bg-transparent focus-visible:outline-none!"
            />
          </div>
        }
      />
      <p className="text-tf-meta text-muted-foreground -mt-1.5 mb-3 max-w-[78ch] text-pretty">
        {completa
          ? `Todos los que vencen en la ventana${enProrroga ? " o pueden estar en prórroga" : ""}, ${ORDEN[orden].como}.`
          : `${ORDEN[orden].primeros}, ${ORDEN[orden].como}. No son todos los que vencen: el resto queda fuera de esta lista.`}{" "}
        La fecha se calcula con la duración del contrato, salvo la marcada como «publicada»; la del nuevo concurso es
        una estimación.
      </p>
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        <Segmented
          aria-label="Ordenar"
          value={orden}
          onChange={onOrden}
          options={[
            { value: "score", label: "Por oportunidad" },
            { value: "concurso", label: "Por nuevo concurso" },
          ]}
        />
        <label htmlFor={casillaId} className="text-tf-meta flex min-h-8 cursor-pointer items-center gap-2 md:min-h-7">
          <Checkbox id={casillaId} checked={enProrroga} onCheckedChange={onEnProrroga} />
          Incluir los que están en prórroga
        </label>
      </div>
      {isLoading ? (
        <PanelLoading height={ALTO} />
      ) : items.length === 0 ? (
        <PanelEmpty
          title="Ningún contrato de la lista coincide con el filtro"
          hint="Prueba con otra empresa, otro órgano u otra palabra del título."
        />
      ) : (
        <TableVirtuoso<RenovacionRow, RenovacionesRowContext>
          style={{ height: ALTO }}
          data={items}
          computeItemKey={(_index, r) => `${r.licitacion_id}-${r.empresa_id ?? r.empresa}`}
          context={{ onRowActivate: onAbrirDetalle }}
          components={renovacionesTableComponents}
          fixedHeaderContent={() => (
            <TableRow>
              <TableHead>Vence</TableHead>
              <TableHead>Contrato</TableHead>
              <TableHead>Nuevo concurso</TableHead>
              <TableHead>Adjudicatario</TableHead>
              <TableHead>Órgano</TableHead>
              <TableHead className="text-right">Importe</TableHead>
              <TableHead className="text-right">Riesgo de cambio</TableHead>
              <TableHead className="text-right">Oportunidad</TableHead>
              <TableHead className="text-right">Acción</TableHead>
            </TableRow>
          )}
          itemContent={(_index, r) => (
            <CeldasRenovacion fila={r} maxScore={maxScore} riesgoAlto={riesgoAlto} onAnticipar={onAnticipar} />
          )}
        />
      )}
    </Panel>
  );
}
