"use client";

import * as React from "react";
import { BarraPct } from "@/components/console/dibujos";
import { plazoVisual, statusLabel, tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Badge } from "@/components/ui/badge";
import { Pista } from "@/components/ui/pista";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { filaQueSeCierra } from "@/lib/movimiento";
import { nombreTecnologia } from "@/lib/tecnologias";
import { cn, formatCompactCurrency } from "@/lib/utils";
import type { RadarTender } from "@/hooks/use-radar";
import { RadarAcciones } from "./radar-acciones";
import { accionRadar } from "./radar-decision";
import { type Descarte, yaDescartada } from "./radar-descarte-motivo";
import { RadarScore } from "./radar-score";
import { RADAR_GRID } from "./radar-shared";
import type { ModoInspector } from "../_hooks/use-media-query";

/**
 * Una señal del Radar: fila de la tabla a partir de `lg`, ficha en columna por
 * debajo.
 *
 * **Es un solo árbol.** Los envoltorios de dentro agrupan la ficha móvil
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
  const plazo = plazoVisual(tender.fecha_limite);
  const tonoDelPlazo = plazo ? tonoPlazo(plazo, "text-muted-foreground") : "text-muted-foreground";
  // Sin inspector que llenar, la fila no se selecciona: pulsarla abre la ficha.
  const enMovil = modo === "tarjeta";
  const tech = nombreTecnologia(tender.tecnologia ?? tender.ml_tech_principal);
  const quien = Boolean(tender.organo_contratacion || tender.ccaa);
  const { accion, generica } = accionRadar(tender, plazo?.dias ?? null, plazo);
  const fuera = yaDescartada(tender.id_externo, descarte);
  const nota = fuera?.texto ?? (generica ? null : accion);
  // A menos de 56 px no caben dos líneas de título y la de datos.
  const compacta = rowHeight < 56;

  return (
    <div
      ref={filaQueSeCierra}
      data-active={isActive}
      aria-current={isActive && !enMovil ? "true" : undefined}
      // El alto fijo de fila es de la tabla: en la ficha el título
      // ocupa dos líneas y recortarla a 44 px la dejaría sin nada.
      style={{ "--tf-radar-fila": `${rowHeight}px` } as React.CSSProperties}
      className={cn(
        "border-divider-subtle relative flex flex-col gap-2 border-b px-4 py-3 md:px-3.5 [@media(max-height:460px)]:gap-1 [@media(max-height:460px)]:py-1.5",
        "lg:grid lg:h-[var(--tf-radar-fila)] lg:items-center lg:py-0",
        RADAR_GRID,
        // Pulsado: el tinte de la fila activa en el mismo frame, sin el fundido
        // del hover. Solo el botón en capa, no «Seguir» ni «Descartar»:
        // `:active` sube a los ancestros.
        "has-[[data-slot=radar-fila-seleccion]:active]:bg-primary-selected has-[[data-slot=radar-fila-seleccion]:active]:duration-0",
        // `/9` y no `/10` en la fila activa: es el tinte que mide
        // `contraste-tokens.test.ts` con las cifras de banda encima. Por debajo
        // de `md` no hay selección que enseñar.
        isActive ? "md:bg-primary-selected" : "hover:bg-primary-hover hover:transition-colors hover:duration-110",
      )}
    >
      {/* Botón en capa (hermano, no ancestro) para evitar nested-interactive; acciones suben con z-10. */}
      <button
        type="button"
        data-slot="radar-fila-seleccion"
        aria-label={`${enMovil ? "Ver ficha de" : "Seleccionar"} ${tender.titulo ?? tender.id_externo}`}
        onClick={() => (enMovil ? onOpenFicha(index) : onSelect(index))}
        onFocus={() => onSelect(index)}
        onKeyDown={(event) => {
          // Intro solo lee: crear la oportunidad es de todo el equipo y tiene su botón.
          if (event.key !== "Enter") return;
          event.preventDefault();
          onSelect(index);
          abrirFicha(tender.id_externo);
          // Ya abierta (J/K la cambian sin salir de la lista), ⏎ pasa a leerla.
          document.querySelector<HTMLElement>('[data-slot="ficha-flotante"]')?.focus({ preventScroll: true });
        }}
        className="focus-visible:ring-ring absolute inset-0 cursor-pointer focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
      />

      <span
        aria-hidden="true"
        className={cn(
          "pointer-events-none absolute inset-y-0 left-0 w-0.5",
          isActive ? "md:bg-primary" : "bg-transparent",
        )}
      />

      <div className="flex min-w-0 items-center gap-3 lg:contents">
        <RadarScore
          tender={tender}
          compacta={compacta}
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
                  // En el móvil no hay pista que enseñar: el toque es de la fila.
                  className="relative z-10 flex-none max-md:pointer-events-none"
                >
                  {tender.elegibilidad === "no_elegible" ? "No elegible" : "Revisar acceso"}
                </Badge>
              </Pista>
            )}
            {tender.pursuit_status && (
              <Pista contenido="Ya es una oportunidad de tu equipo">
                <Badge size="sm" className="relative z-10 flex-none max-md:pointer-events-none">
                  <span className="sr-only">Oportunidad: </span>
                  {statusLabel(tender.pursuit_status)}
                </Badge>
              </Pista>
            )}
            {/* Dos líneas salvo en la fila compacta (`line-clamp-1` en vez de `truncate` para que mande `lg:`). */}
            <span
              className={cn(
                "text-tf-body line-clamp-2 min-w-0 leading-tight font-medium",
                compacta && "lg:line-clamp-1",
                isActive && "md:text-foreground md:font-semibold",
              )}
            >
              <TituloLicitacion titulo={tender.titulo ?? tender.id_externo} unaLinea={compacta ? "lg" : undefined} />
            </span>
          </div>
          {/* Encoge el nombre del órgano, que el inspector repite entero. Lo que se
              compara de fila en fila (la acción, solo si es propia de esta señal;
              la comunidad; la tecnología) sale entero o no sale: lo que no cabe
              salta a una segunda línea que la altura esconde. En la tabla los
              códigos hacen lo mismo detrás; en la ficha llevan su propia línea. */}
          <div className="text-tf-meta text-muted-foreground mt-0.5 flex min-w-0 flex-wrap items-baseline gap-x-1 lg:h-[1lh] lg:overflow-hidden">
            <span className="flex h-[1lh] max-w-full min-w-0 flex-wrap items-baseline gap-x-1 overflow-hidden">
              {nota && (
                <>
                  <span className="text-foreground flex-none font-medium">{nota}</span>
                  {(quien || tech) && <span className="flex-none">·</span>}
                </>
              )}
              {tender.organo_contratacion && (
                <span className="max-w-max min-w-0 grow basis-20 truncate">{tender.organo_contratacion}</span>
              )}
              {tender.ccaa && (
                <span className="flex-none">
                  {tender.organo_contratacion && "· "}
                  {tender.ccaa}
                </span>
              )}
              {/* Entre `lg` y `xl` la tecnología tiene columna (ver `RADAR_GRID`). */}
              {tech ? (
                <span className="flex-none lg:max-xl:hidden">
                  {quien && "· "}
                  {tech}
                </span>
              ) : null}
            </span>
            <span className="text-tf-micro font-mono max-lg:basis-full max-lg:truncate lg:contents">
              <span>
                <span className="max-lg:hidden">· </span>
                {tender.expediente ?? tender.id_externo}
              </span>
              {tender.cpv && (
                <>
                  {" "}
                  <span>· CPV {tender.cpv}</span>
                </>
              )}
            </span>
          </div>
        </div>
      </div>

      <div className="hidden min-w-0 lg:max-xl:block">
        {tech ? (
          // Neutra: el azul de la fila es el de la puntuación.
          <Badge size="sm" className="block max-w-full justify-self-start truncate leading-5">
            {tech}
          </Badge>
        ) : (
          <span className="text-tf-micro text-muted-foreground">—</span>
        )}
      </div>

      {/* En la ficha, importe, plazo y acciones comparten línea. En móvil se
          aprietan los huecos y la barra para que quepan con «339,2 mil €»; en
          una pantalla más estrecha las acciones bajan a la suya. */}
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 max-sm:gap-x-2 lg:contents">
        <span className="tf-tnum text-tf-body font-semibold lg:text-right">
          {formatCompactCurrency(tender.importe)}
        </span>

        <div className="flex flex-none flex-col items-end gap-1.5">
          <span className={cn("tf-tnum text-tf-body leading-none font-semibold", tonoDelPlazo)}>
            {plazo ? `${plazo.dias} d` : "—"}
          </span>
          <BarraPct
            pct={plazo?.pct ?? 0}
            color="currentColor"
            className={cn("h-0.5 w-14 rounded-sm max-sm:w-10", tonoDelPlazo)}
          />
        </div>

        <RadarAcciones
          tender={tender}
          isActive={isActive}
          inerte={enTabla && !isActive}
          modo={modo}
          fuera={fuera}
          onDismiss={() => onDismiss(tender)}
          onFollowed={(ahoraSigue) => onFollowed(tender, ahoraSigue)}
          onOpenPursuit={() => onOpenPursuit(tender)}
          onOpenFicha={() => onOpenFicha(index)}
        />
      </div>
    </div>
  );
}
