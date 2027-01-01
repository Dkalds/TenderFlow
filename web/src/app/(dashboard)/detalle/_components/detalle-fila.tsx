"use client";

import { CotaScore } from "@/components/console/chip-banda";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { SeguirBoton } from "@/components/seguir-boton";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Checkbox } from "@/components/ui/checkbox";
import { Pista } from "@/components/ui/pista";
import { StatusBadge } from "@/components/ui/status-badge";
import { estadoLabel } from "@/lib/estados";
import { cn, formatCompactCurrency, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import type { MergedRow } from "../_hooks/detalle-table-model";
import { DONDE_LO_QUE_SIGUES, FiltroCruzado, Procedimiento, RotuloMovil, Tecnologia } from "./detalle-celdas";
import { DiasPlazo } from "./dias-plazo";

const SEPARADOR = <span aria-hidden="true">·</span>;

/**
 * Una fila de la tabla, con sus celdas en el orden de `columnasDe`: sin esa
 * correspondencia el `<colgroup>` reparte anchos sobre columnas equivocadas.
 *
 * Tres formas del mismo dato: cómoda (título, contexto y expediente), compacta
 * (una línea) y con la ficha al lado (título y órgano, importe con su plazo y
 * score). Por debajo de `md`, tarjeta: título, órgano, códigos y una línea con
 * importe, plazo, estado y tecnología. La casilla y la estrella van en el margen
 * izquierdo y el score en la esquina, fuera del flujo, para que quepan cuatro.
 *
 * Los dos filtros cruzados (CCAA y Tecnología) son botones porque filtran; lo
 * demás es dato.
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
  conFicha = false,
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
  /** La ficha está al lado: solo las columnas de `columnasDe(true)`. */
  conFicha?: boolean;
  /** Refetch en curso: la página anterior sigue en pantalla, atenuada. */
  atenuada: boolean;
  onOpen: (index: number, id: string) => void;
  onToggleSelect: (id: string) => void;
  onToggleCcaa: (ccaa: string) => void;
  onToggleTecnologia: (tecnologia: string) => void;
}) {
  const plazo = plazoVisual(row.fecha_limite);
  const celda = compact ? "py-1 align-middle" : "py-1.5";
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
        compact ? "h-9" : "h-14",
        "border-divider-subtle relative cursor-pointer border-b align-top transition-colors duration-110 ease-out",
        atenuada && "opacity-60",
        open ? "bg-primary-selected" : picked ? "bg-primary-hover" : "hover:bg-primary-hover",
        // Pulsado de la fila, salvo cuando lo pulsado es la casilla, «Seguir» o un filtro: `:active`
        // sube a los ancestros. Llega sin transición y se va con la de la fila.
        !open &&
          "[&:active:not(:has(button:active))]:bg-primary-selected [&:active:not(:has(button:active))]:duration-0",
        isCursor && !open && "ring-primary-line ring-1 ring-inset",
        "max-md:flex max-md:h-auto max-md:flex-wrap max-md:items-center max-md:gap-x-2 max-md:gap-y-1.5 max-md:py-3 max-md:pr-4 max-md:pl-11 max-md:[&>td]:p-0",
      )}
    >
      <td className={cn("px-1 pl-6 max-md:absolute max-md:top-3 max-md:left-4", celda)}>
        <Checkbox
          className="diana-tactil relative mt-0.5 block h-3.5 w-3.5 pointer-fine:after:absolute pointer-fine:after:-inset-1.5 pointer-fine:after:content-['']" // diana de 26 px con ratón y de 44 con el dedo
          aria-label={`Seleccionar ${row.titulo}`}
          checked={picked}
          onCheckedChange={() => onToggleSelect(row.id_externo)}
          onClick={(event) => event.stopPropagation()}
        />
      </td>
      {/* Bajo la casilla: su diana de 44 px acaba donde empieza la de la estrella. */}
      <td className={cn("max-md:absolute max-md:top-13 max-md:left-1.25", celda)}>
        <div className={cn("flex items-center gap-1 max-md:gap-0", !compact && "md:-mt-0.5")}>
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
          {/* El control único de ADR-031 §C (el mismo del Radar), con la piel de esta tabla. */}
          <Pista contenido={DONDE_LO_QUE_SIGUES}>
            <SeguirBoton
              targetType="licitacion"
              targetId={row.id_externo}
              etiqueta={row.titulo}
              variante="icono"
              icono="estrella"
              clases={{
                base: "tf-pressable max-md:diana-tactil grid h-6 w-6 place-items-center rounded-md",
                activo: "text-primary",
                inactivo: "text-muted-foreground",
              }}
            />
          </Pista>
        </div>
      </td>
      <td className={cn("min-w-0 px-2 max-md:basis-full", celda)}>
        <div className={cn("min-w-0", compact && "md:flex md:items-baseline md:gap-3")}>
          {/* El texto entero va en el DOM (lo recorta el CSS, así que el lector
              lo lee completo) y la `Pista` lo enseña al puntero. */}
          <Pista contenido={row.titulo}>
            <span
              className={cn(
                // En la tarjeta deja libre la esquina del score, también si el título es de una línea.
                "text-tf-body leading-snug text-pretty max-md:min-h-6 max-md:pr-12",
                compact ? "max-md:line-clamp-2 md:min-w-0 md:truncate" : "line-clamp-2",
                open ? "text-foreground font-semibold" : "font-medium",
              )}
            >
              <TituloLicitacion titulo={row.titulo ?? ""} unaLinea={compact ? "md" : undefined} />
            </span>
          </Pista>
          <div
            className={cn(
              "text-tf-meta text-muted-foreground flex min-w-0 items-baseline gap-1.5",
              // En una línea, el órgano se encoge antes de que el título pierda una letra.
              compact ? "max-md:mt-0.5 md:flex-[0_1000_auto] md:overflow-hidden xl:min-w-40" : "mt-0.5",
            )}
          >
            {row.organo_contratacion && (
              <Pista contenido={row.organo_contratacion}>
                <span className="min-w-0 truncate">{row.organo_contratacion}</span>
              </Pista>
            )}
            {row.ccaa && (
              <span className={cn("flex flex-none items-baseline gap-1.5", compact && "md:max-xl:hidden")}>
                {row.organo_contratacion && SEPARADOR}
                <FiltroCruzado
                  valor={row.ccaa}
                  activo={ccaaOn}
                  onToggle={onToggleCcaa}
                  className={cn(
                    // Diana de 24 px en la tarjeta sin que la línea crezca (WCAG 2.5.8).
                    "rounded-sm px-0.5 transition-colors max-md:-my-1 max-md:py-1",
                    ccaaOn ? "bg-primary-selected text-primary font-medium" : "hover:text-foreground",
                  )}
                />
              </span>
            )}
            {row.procedimiento && !compact && !conFicha && (
              <>
                {(row.organo_contratacion || row.ccaa) && SEPARADOR}
                <Procedimiento procedimiento={row.procedimiento} tramitacion={row.tramitacion} />
              </>
            )}
          </div>
          {!conFicha && (
            // En compacta la fila es una sola línea, pero solo desde `md`: la tarjeta del móvil sí lo lleva.
            <div
              className={cn(
                "tf-tnum text-tf-micro text-muted-foreground mt-0.5 flex min-w-0 items-baseline gap-1.5 font-mono max-md:flex-wrap",
                compact && "md:hidden",
              )}
            >
              {/* El número de expediente, no la clave: `expediente` es el id sin
                  prefijo de fuente ni órgano (fase A del RFC de identidad PLACSP). */}
              <span className="truncate md:min-w-[10ch]">{row.expediente ?? row.id_externo}</span>
              {row.cpv && (
                // Sin ancho para los tres, el CPV se lee en la ficha.
                <span className="flex flex-none gap-1.5 md:max-xl:hidden">
                  {SEPARADOR}
                  <span>CPV {row.cpv}</span>
                </span>
              )}
              {row.fecha_publicacion && (
                <>
                  {/* En la tarjeta la fecha cae a otra línea si el expediente es largo, y el punto quedaría colgando. */}
                  <span className="max-md:hidden">{SEPARADOR}</span>
                  {/* En sans hasta `lg`: en mono no cabía junto al expediente. */}
                  <span className="min-w-0 truncate max-lg:font-sans">
                    pub. {formatFechaExpediente(row.fecha_publicacion)}
                  </span>
                </>
              )}
            </div>
          )}
        </div>
      </td>
      {!conFicha && (
        // En la tarjeta cierra la línea del importe: se recorta a lo que queda y solo baja si no le quedan 56 px.
        <td className={cn("min-w-0 px-1 max-md:order-last max-md:flex-1 max-md:basis-14", celda)}>
          <RotuloMovil columna="tecnologia" />
          <Tecnologia row={row} activo={tecOn} onToggle={onToggleTecnologia} />
        </td>
      )}
      <td className={cn("tf-tnum text-tf-body px-2 text-right font-semibold whitespace-nowrap", celda)}>
        <RotuloMovil columna="importe" />
        {compact ? formatCompactCurrency(row.importe) : formatCurrency(row.importe)}
        {conFicha &&
          (plazo ? (
            <DiasPlazo plazo={plazo} corto={compact} className={compact ? "ml-2" : "mt-0.5 block"} />
          ) : (
            <span className={cn("text-tf-meta text-muted-foreground font-normal", compact ? "ml-2" : "mt-0.5 block")}>
              Sin fecha
            </span>
          ))}
      </td>
      {!conFicha && (
        <td className={cn("px-2 whitespace-nowrap max-md:flex max-md:items-baseline max-md:gap-1.5", celda)}>
          <RotuloMovil columna="fecha_limite" />
          {row.fecha_limite ? (
            <>
              <span className={cn("tf-tnum text-tf-meta", compact ? "md:mr-2" : "md:block")}>
                {formatFechaExpediente(row.fecha_limite)}
              </span>
              {plazo && <DiasPlazo plazo={plazo} corto={compact} />}
            </>
          ) : (
            <span className="text-tf-meta text-muted-foreground">Sin fecha</span>
          )}
        </td>
      )}
      {!conFicha && (
        <td
          className={cn(
            "px-1",
            // En la tarjeta solo se ve el estado que cambia algo: publicada es lo normal.
            estadoLabel(row.estado) === "Publicada" ? "max-md:sr-only" : "max-md:flex",
            celda,
          )}
        >
          {/* Con estado, la chapa ya se nombra «Estado: Publicada»; sin él pinta
              una raya sin nombre, y ahí sí hace falta el rótulo. */}
          {!row.estado && <RotuloMovil columna="estado" />}
          <StatusBadge value={row.estado} kind="estado" className="text-tf-micro" />
        </td>
      )}
      <td className={cn("px-1 pr-6 text-right max-md:absolute max-md:top-3 max-md:right-4", celda)}>
        <RotuloMovil columna="score" />
        <Pista contenido={row.band ?? "Sin puntuar"}>
          <CotaScore score={row.score} banda={row.band} className={cn(!compact && "md:-mt-0.5")} />
        </Pista>
        <span className="sr-only"> {row.band ?? "Sin puntuar"}</span>
      </td>
    </tr>
  );
}
