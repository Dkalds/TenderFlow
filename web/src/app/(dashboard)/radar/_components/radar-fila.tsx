"use client";

import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Pista } from "@/components/ui/pista";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, daysLeft, formatCompactCurrency } from "@/lib/utils";
import type { RadarTender } from "@/hooks/use-radar";
import { RadarAcciones } from "./radar-acciones";
import { accionRadar } from "./radar-decision";
import type { Descarte } from "./radar-descarte-motivo";
import { RadarScore } from "./radar-score";
import { OCULTO_SI_ESTRECHA, RADAR_GRID, claseFondoBanda, urgency } from "./radar-shared";
import type { ModoInspector } from "../_hooks/use-media-query";

/**
 * Una señal del Radar: fila de la tabla a partir de `lg`, ficha en columna por
 * debajo.
 *
 * **Es un solo árbol.** Los cuatro envoltorios de dentro agrupan la ficha móvil
 * y se disuelven con `lg:contents`: a partir de `lg` sus hijos caen directos en
 * la rejilla, en el mismo orden que rotula la cabecera. Es lo que permite que
 * ficha y fila no puedan divergir — una segunda lista `lg:hidden` sí podría.
 *
 * **La selección no se anima.** J/K es la acción más repetida del Radar: la
 * fila que entra y la que sale cambian de fondo al instante, y la banda lateral
 * también. Solo el hover funde al entrar (la transición existe mientras dura el
 * hover), y el pulsado del botón en capa tiñe la fila en el mismo frame.
 */
export function RadarFila({
  tender,
  index,
  isActive,
  isNew,
  rowHeight,
  enTabla,
  modo,
  onSelect,
  onDismiss,
  onFollowed,
  onOpenPursuit,
  onOpenFicha,
  onExplicacion,
  afinidadOrigen,
  descarte,
}: {
  tender: RadarTender;
  index: number;
  isActive: boolean;
  isNew: boolean;
  rowHeight: number;
  /**
   * De dónde sale el portfolio con el que se calculó la afinidad (S2.4). Es
   * de la respuesta entera, no de la fila: el scorer lo resuelve una vez por
   * petición. Sin él el desglose calla, que es lo correcto contra un backend
   * que aún no lo mande.
   */
  afinidadOrigen?: string | null;
  /** A partir de `lg` las acciones ocultas salen del orden de tabulación. */
  enTabla: boolean;
  modo: ModoInspector;
  onSelect: (index: number) => void;
  onDismiss: (tender: RadarTender) => void;
  /** Tras alternar «Seguir» (lo hace `SeguirBoton`), con el estado nuevo. */
  onFollowed: (tender: RadarTender, ahoraSigue: boolean) => void;
  onOpenPursuit: (tender: RadarTender) => void;
  onOpenFicha: (index: number) => void;
  /** F1.3 — se abrió «cómo se compone esta puntuación» de esta fila. */
  onExplicacion?: (tender: RadarTender) => void;
  descarte: Descarte;
}) {
  const days = daysLeft(tender.fecha_limite);
  const urg = urgency(days);
  const tech = nombreTecnologia(tender.tecnologia ?? tender.ml_tech_principal);
  const { accion, generica } = accionRadar(tender, days);

  return (
    <div
      data-active={isActive}
      aria-current={isActive ? "true" : undefined}
      // El alto fijo de fila es de la tabla: en la ficha el título
      // ocupa dos líneas y recortarla a 44 px la dejaría sin nada.
      style={{ "--tf-radar-fila": `${rowHeight}px` } as React.CSSProperties}
      className={cn(
        "border-divider-subtle relative flex flex-col gap-2 border-b px-3 py-3 md:px-3.5 [@media(max-height:460px)]:gap-1 [@media(max-height:460px)]:py-1.5",
        "lg:grid lg:h-[var(--tf-radar-fila)] lg:items-center lg:py-0",
        RADAR_GRID,
        // `/9` y no `/10` en la fila activa: es el tinte que mide
        // `contraste-tokens.test.ts` con las cifras de banda encima.
        isActive
          ? "bg-primary-selected"
          : cn(
              "hover:bg-primary-hover hover:transition-colors hover:duration-110",
              // Pulsado: el tinte de la fila activa en el mismo frame, sin el
              // fundido del hover. Solo el botón en capa, no «Seguir» ni
              // «Descartar»: `:active` sube a los ancestros.
              "has-[[data-slot=radar-fila-seleccion]:active]:bg-primary-selected has-[[data-slot=radar-fila-seleccion]:active]:duration-0",
            ),
      )}
    >
      {/* Botón en capa (hermano, no ancestro) para evitar nested-interactive; acciones suben con z-10. */}
      <button
        type="button"
        data-slot="radar-fila-seleccion"
        aria-label={`Seleccionar ${tender.titulo}`}
        onClick={() => onSelect(index)}
        onFocus={() => onSelect(index)}
        onKeyDown={(event) => {
          // Intro solo lee: crear la oportunidad es de todo el equipo y tiene su botón.
          if (event.key !== "Enter") return;
          event.preventDefault();
          onSelect(index);
          abrirFicha(tender.id_externo);
        }}
        className="focus-visible:ring-ring absolute inset-0 cursor-pointer focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
      />

      <span
        aria-hidden="true"
        className={cn(
          "pointer-events-none absolute inset-y-0 left-0 w-0.5",
          isActive ? claseFondoBanda(tender.band) : "bg-transparent",
        )}
      />

      <div className="flex min-w-0 items-center gap-3 lg:contents">
        <RadarScore
          tender={tender}
          sinInspector={modo === "tarjeta"}
          descarte={descarte}
          onExplicacion={onExplicacion}
          afinidadOrigen={afinidadOrigen}
        />

        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 items-center gap-1.5">
            {isNew && (
              <Badge variant="success" size="sm" className="flex-none">
                Nueva
              </Badge>
            )}
            {(tender.elegibilidad === "no_elegible" || tender.elegibilidad === "revisar") && (
              <Pista
                contenido={
                  tender.motivos_inelegibilidad?.join(" ") ||
                  (tender.elegibilidad === "no_elegible"
                    ? "Consta un impedimento de acceso o solvencia."
                    : "Comprueba el acceso o la admisión en el marco.")
                }
              >
                <Badge
                  variant={tender.elegibilidad === "no_elegible" ? "destructive" : "warning"}
                  size="sm"
                  className="relative z-10 flex-none"
                >
                  {tender.elegibilidad === "no_elegible" ? "No elegible" : "Revisar acceso"}
                </Badge>
              </Pista>
            )}
            {/* Dos líneas en móvil, una en tabla (`line-clamp-1` en vez de `truncate` para que mande `lg:`). */}
            <span
              className={cn(
                "text-tf-body line-clamp-2 min-w-0 lg:line-clamp-1",
                isActive ? "text-foreground font-semibold" : "font-medium",
              )}
            >
              {tender.titulo}
            </span>
          </div>
          {/* Flujo inline, no flex: `text-overflow` se ignora en un
              contenedor flex y la línea se cortaría a medias. La mono solo
              para los códigos (expediente y CPV); la comunidad es una palabra.
              La acción solo sale si es propia de esta señal (plazo, presupuesto,
              órgano): «Revisar los avisos» en las doce filas no distinguía ninguna. */}
          <div className="text-tf-micro text-muted-foreground mt-0.5 block truncate">
            {!generica && (
              <>
                <span className="text-foreground font-medium">{accion}</span> ·{" "}
              </>
            )}
            <span className="font-mono">
              {[tender.expediente ?? tender.id_externo, tender.cpv ? `CPV ${tender.cpv}` : null]
                .filter(Boolean)
                .join(" · ")}
            </span>
            {tender.ccaa ? <> · {tender.ccaa}</> : null}
            {/* Desde `xl` la tecnología no tiene columna (el inspector anclado
                se come el ancho, ver `RADAR_GRID`): va aquí, en texto. */}
            {tech ? <span className="hidden xl:inline"> · {tech}</span> : null}
          </div>
        </div>
      </div>

      {/* Órgano y tecnología son las dos columnas que se subordinan
          en móvil: siguen ahí, en una línea secundaria bajo el
          título, en vez de competir con score, plazo e importe. */}
      <div className="flex min-w-0 items-center justify-between gap-2 lg:contents">
        <span className={cn("text-tf-meta text-muted-foreground min-w-0 flex-1 truncate", OCULTO_SI_ESTRECHA)}>
          {tender.organo_contratacion ?? "—"}
        </span>

        {/* `xl:hidden`: desde `xl` la rejilla no tiene esta columna y la
            tecnología va en la línea del título. */}
        {tech ? (
          <Badge
            variant="info"
            size="sm"
            className="block max-w-[46%] flex-none justify-self-start truncate leading-5 lg:max-w-full xl:hidden"
          >
            {tech}
          </Badge>
        ) : (
          <span className="text-tf-micro text-muted-foreground flex-none xl:hidden">—</span>
        )}
      </div>

      <div className="flex items-center justify-between gap-3 lg:contents">
        <span className="tf-tnum text-tf-body font-semibold lg:text-right">
          {formatCompactCurrency(tender.importe)}
        </span>

        <div className="flex flex-none flex-col items-end gap-1.5">
          <span className={cn("tf-tnum text-tf-meta leading-none font-semibold", urg.texto)}>
            {days != null ? `${days} d` : "—"}
          </span>
          {/* La mecha se pinta ya en su valor: una transición entre dos
              expedientes diría que uno de ellos cambió. */}
          <span className="bg-muted-foreground/20 block h-0.5 w-14 overflow-hidden rounded-sm">
            <span className={cn("block h-full", urg.fondo, urg.ancho)} />
          </span>
        </div>
      </div>

      <RadarAcciones
        tender={tender}
        isActive={isActive}
        inerte={enTabla && !isActive}
        conFicha={modo !== "anclado"}
        onDismiss={() => onDismiss(tender)}
        onFollowed={(ahoraSigue) => onFollowed(tender, ahoraSigue)}
        onOpenPursuit={() => onOpenPursuit(tender)}
        onOpenFicha={() => onOpenFicha(index)}
      />
    </div>
  );
}
