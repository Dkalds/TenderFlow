"use client";

import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { SeguirBoton } from "@/components/seguir-boton";
import { Checkbox } from "@/components/ui/checkbox";
import { Pista } from "@/components/ui/pista";
import { StatusBadge } from "@/components/ui/status-badge";
import { cn, formatCompactCurrency, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { claseFondoBanda } from "../../radar/_components/radar-shared";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { resolverCodigo } from "@/lib/procedimientos";
import { nombreTecnologia } from "@/lib/tecnologias";
import type { MergedRow } from "../_hooks/detalle-table-model";
import { FiltroCruzado, RotuloMovil } from "./detalle-celdas";

/**
 * F1.7 — procedimiento legible, con la tramitación y la definición en la
 * `Pista`. Sin `?` por fila: serían veinticinco paradas de tabulación más
 * dentro de filas que ya son focusables; la definición entera está en la
 * ficha. Un código sin catalogar se ve tal cual, con su aviso en el texto.
 */
function Procedimiento({
  procedimiento,
  tramitacion,
}: {
  procedimiento: string | null | undefined;
  tramitacion: string | null | undefined;
}) {
  const { data: meta } = useMetaFilters();
  const proc = resolverCodigo(meta, "procedimiento", procedimiento);
  const tram = resolverCodigo(meta, "tramitacion", tramitacion);
  if (!proc) return null;
  const texto = proc.catalogado ? proc.etiqueta : `${proc.codigo} (código no catalogado)`;
  const pista = [
    proc.descripcion,
    tram ? `Tramitación: ${tram.catalogado ? tram.etiqueta : `${tram.codigo} (no catalogada)`}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <Pista contenido={pista || null}>
      <span className="flex-none">{texto}</span>
    </Pista>
  );
}

const SEPARADOR = <span aria-hidden="true">·</span>;

/**
 * Una fila de la tabla de Detalle, en el orden de `COLUMNS`: sin esa
 * correspondencia el `<colgroup>` reparte anchos sobre columnas equivocadas.
 *
 * La celda «Licitación» reúne en tres líneas lo que antes eran seis columnas:
 * el título entero; órgano, CCAA y procedimiento; expediente, CPV y fecha de
 * publicación. Los dos filtros cruzados (CCAA y Tecnología) son botones porque
 * filtran; lo demás es dato. En móvil, tarjeta (ver `DetalleTabla`).
 */
export function DetalleFila({
  row,
  index,
  open,
  picked,
  isCursor,
  ccaaOn,
  tecOn,
  compact,
  atenuada,
  onOpen,
  onToggleSelect,
  onToggleCcaa,
  onToggleTecnologia,
}: {
  row: MergedRow;
  index: number;
  open: boolean;
  picked: boolean;
  isCursor: boolean;
  ccaaOn: boolean;
  tecOn: boolean;
  compact: boolean;
  /** Refetch en curso: la página anterior sigue en pantalla, atenuada. */
  atenuada: boolean;
  onOpen: (index: number, id: string) => void;
  onToggleSelect: (id: string) => void;
  onToggleCcaa: (ccaa: string) => void;
  onToggleTecnologia: (tecnologia: string) => void;
}) {
  const plazo = plazoVisual(row.fecha_limite);
  const celda = compact ? "py-1" : "py-2";
  return (
    <tr
      data-detalle-row={isCursor ? "cursor" : undefined}
      tabIndex={0}
      aria-selected={picked}
      onClick={() => onOpen(index, row.id_externo)}
      onKeyDown={(event) => {
        // Intro o Espacio en un control de la fila son de ese control.
        if (event.target !== event.currentTarget) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onOpen(index, row.id_externo);
        }
      }}
      className={cn(
        // Alto en clase, no en `style`: la fila se pinta en servidor (C2.8).
        compact ? "h-[44px]" : "h-[64px]",
        "border-divider-subtle relative cursor-pointer border-b align-top transition-colors duration-110 ease-out",
        atenuada && "opacity-60",
        open ? "bg-primary-selected" : picked ? "bg-primary-hover" : "hover:bg-primary-hover",
        // Pulsado de la fila, salvo cuando lo pulsado es la casilla, «Seguir» o un filtro: `:active`
        // sube a los ancestros. Llega sin transición y se va con la de la fila.
        !open &&
          "[&:active:not(:has(button:active))]:bg-primary-selected [&:active:not(:has(button:active))]:duration-0",
        isCursor && !open && "ring-primary-line ring-1 ring-inset",
        "max-md:flex max-md:h-auto! max-md:flex-wrap max-md:items-start max-md:gap-x-2 max-md:gap-y-1.5 max-md:py-3 max-md:pr-3 max-md:pl-19 max-md:[&>td]:p-0",
      )}
    >
      <td className={cn("relative px-1 pl-3.5 max-md:-ml-16 max-md:w-4", celda)}>
        <span
          aria-hidden="true"
          className={cn(
            "absolute inset-y-0 left-0 w-0.5 transition-colors duration-110 ease-out",
            open ? claseFondoBanda(row.band) : "bg-transparent",
          )}
        />
        <Checkbox
          className="diana-tactil relative mt-0.5 h-3.5 w-3.5 pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']" // diana de 26 px con ratón y de 44 con el dedo
          aria-label={`Seleccionar ${row.titulo}`}
          checked={picked}
          onCheckedChange={() => onToggleSelect(row.id_externo)}
          onClick={(event) => event.stopPropagation()}
        />
      </td>
      <td className={celda}>
        <div className="flex items-center gap-1">
          {/* El punto lo dice un texto `sr-only` y la `Pista` lo enseña al
              puntero, sin sumar una parada de tabulación por fila. */}
          <span className="grid w-1.5 flex-none place-items-center">
            {row.isNew && (
              <Pista contenido="Publicada desde tu última visita">
                <span className="bg-foreground block h-1.5 w-1.5 rounded-full">
                  <span className="sr-only">Publicada desde tu última visita</span>
                </span>
              </Pista>
            )}
          </span>
          {/* El control único de ADR-031 §C (el mismo del Radar), con la piel
              y los nombres accesibles de siempre de esta tabla. */}
          <SeguirBoton
            targetType="licitacion"
            targetId={row.id_externo}
            variante="icono"
            icono="estrella"
            nombreAccesible={{ seguir: "Añadir a favoritos", dejar: "Quitar de favoritos" }}
            clases={{
              base: "tf-pressable grid h-6 w-6 place-items-center rounded-md",
              activo: "text-primary",
              inactivo: "text-muted-foreground",
            }}
          />
        </div>
      </td>
      <td className={cn("min-w-0 px-1 max-md:flex-1 max-md:basis-[calc(100%-1rem)]", celda)}>
        {/* El texto entero va en el DOM (lo recorta el CSS, así que el lector
            lo lee completo) y la `Pista` lo enseña al puntero. */}
        <Pista contenido={row.titulo}>
          <span
            className={cn(
              "text-tf-body block leading-snug text-pretty",
              compact ? "truncate" : "line-clamp-2",
              open ? "text-foreground font-semibold" : "font-medium",
            )}
          >
            {row.titulo}
          </span>
        </Pista>
        <div className="text-tf-meta text-muted-foreground mt-0.5 flex min-w-0 items-baseline gap-1.5">
          {row.organo_contratacion && (
            <Pista contenido={row.organo_contratacion}>
              <span className="min-w-0 truncate">{row.organo_contratacion}</span>
            </Pista>
          )}
          {row.organo_contratacion && row.ccaa && SEPARADOR}
          {row.ccaa && (
            <FiltroCruzado
              valor={row.ccaa}
              activo={ccaaOn}
              onToggle={onToggleCcaa}
              className={cn(
                "flex-none rounded-sm px-0.5 transition-colors",
                ccaaOn ? "bg-primary-selected text-primary font-medium" : "hover:text-foreground",
              )}
            />
          )}
          {row.procedimiento && (row.organo_contratacion || row.ccaa) && SEPARADOR}
          <Procedimiento procedimiento={row.procedimiento} tramitacion={row.tramitacion} />
        </div>
        <div className="tf-tnum text-tf-micro text-muted-foreground mt-0.5 flex min-w-0 items-baseline gap-1.5 font-mono max-md:flex-wrap">
          {/* El número de expediente, no la clave: `expediente` es el id sin
              prefijo de fuente ni órgano (fase A del RFC de identidad PLACSP). */}
          <span className="min-w-[10ch] truncate">{row.expediente ?? row.id_externo}</span>
          {row.cpv && (
            <>
              {SEPARADOR}
              <span className="flex-none">CPV {row.cpv}</span>
            </>
          )}
          {row.fecha_publicacion && (
            <>
              {SEPARADOR}
              <span className="min-w-0 truncate">pub. {formatFechaExpediente(row.fecha_publicacion)}</span>
            </>
          )}
        </div>
      </td>
      <td className={cn("px-1", celda)}>
        <RotuloMovil columna="tecnologia" />
        {row.tecnologia ? (
          <FiltroCruzado
            valor={row.tecnologia}
            texto={nombreTecnologia(row.tecnologia)}
            activo={tecOn}
            onToggle={onToggleTecnologia}
            className={cn(
              "text-tf-micro block max-w-full truncate rounded-md border px-1.5 py-0.5 text-left font-medium transition-colors",
              // Los tonos del chip pulsable de la casa: gris en reposo, tinte al filtrar.
              tecOn
                ? "border-primary-line bg-primary-selected text-foreground"
                : "border-divider text-muted-foreground hover:text-foreground",
            )}
          />
        ) : row.ml_tech_principal ? (
          // Sin término del diccionario, la etiqueta del clasificador. No es
          // filtro cruzado: el filtro de tecnología busca en el diccionario y
          // con ella devolvería cero filas. El borde discontinuo la distingue.
          <Pista contenido="Tecnología estimada">
            <span className="border-input text-tf-micro text-muted-foreground block max-w-full truncate rounded-md border border-dashed px-1.5 py-0.5 font-medium">
              {nombreTecnologia(row.ml_tech_principal)}
              <span className="sr-only"> (estimada)</span>
            </span>
          </Pista>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </td>
      <td className={cn("tf-tnum text-tf-meta px-1 text-right font-semibold max-md:text-left", celda)}>
        <RotuloMovil columna="importe" />
        {compact ? formatCompactCurrency(row.importe) : formatCurrency(row.importe)}
      </td>
      <td className={cn("px-1", celda)}>
        <RotuloMovil columna="fecha_limite" />
        {row.fecha_limite ? (
          <>
            <span className="tf-tnum text-tf-meta block">{formatFechaExpediente(row.fecha_limite)}</span>
            {plazo && <span className={cn("text-tf-micro block font-medium", plazo.clases.texto)}>{plazo.texto}</span>}
          </>
        ) : (
          <span className="text-tf-meta text-muted-foreground">Sin fecha</span>
        )}
      </td>
      <td className={cn("px-1", celda)}>
        {/* Con estado, la chapa ya se nombra «Estado: Publicada»; sin él pinta
            una raya sin nombre, y ahí sí hace falta el rótulo. */}
        {!row.estado && <RotuloMovil columna="estado" />}
        <StatusBadge value={row.estado} kind="estado" className="text-tf-micro" />
      </td>
      <td className={cn("truncate px-1 pr-3.5 whitespace-nowrap", celda)}>
        <RotuloMovil columna="score" />
        <span
          className={cn("mr-1.5 inline-block h-1.5 w-1.5 rounded-full align-middle", claseFondoBanda(row.band))}
          aria-hidden="true"
        />
        <span className="tf-tnum text-tf-meta mr-1.5 font-semibold">
          {row.score != null ? Math.round(row.score) : "—"}
        </span>
        <span className="text-tf-micro text-muted-foreground">{row.band ?? ""}</span>
      </td>
    </tr>
  );
}
