"use client";

import * as React from "react";
import { ExternalLink, Loader2 } from "lucide-react";
import { AVISO_PESTANA_NUEVA } from "@/components/ui/aviso-pestana-nueva";
import { SeguirBoton } from "@/components/seguir-boton";
import { CompararBoton } from "@/components/pliego/comparar-boton";
import { Button } from "@/components/ui/button";
import type { AccionAplazar, RadarTender } from "@/hooks/use-radar";
import { fuenteLinkLabel } from "@/lib/fuentes";
import { urlHttp } from "@/lib/url-http";
import { DescarteConMotivoBoton, type Descarte } from "./radar-descarte-motivo";

/**
 * Barra de acciones del inspector, fija al pie.
 *
 * El orden es el de la decisión, en dos filas: arriba lo que se decide sin
 * salir del Radar (descartar, seguir, comparar); abajo abrir oportunidad a todo
 * el ancho —es lo que se hace con una señal que interesa— y el anuncio original
 * al final, que es una salida del producto.
 *
 * En una sola fila no caben: la columna anclada mide 432 px desde `xl`, y las
 * cinco acciones piden 460 («Seguir», «Comparar») o 516 («Siguiendo», «En
 * comparación»). Así fueron desde que entró «Comparar» (#317) hasta
 * 2026-09-26: «Abrir oportunidad» se partía en dos líneas, el enlace externo
 * quedaba fuera de la columna y la barra horizontal que eso abría en
 * `#main-content` alargaba el documento. Lo vigila `e2e/responsive.spec.ts`.
 *
 * El enlace a la fuente sólo aparece si la señal trae URL, y su etiqueta la
 * escribe `fuenteLinkLabel` con el nombre de la fuente: «Ver en PLACSP» dice
 * a dónde lleva; «Abrir enlace externo» no dice nada a quien usa lector de
 * pantalla.
 *
 * Encima, la fila «Más tarde» (F5.6): **silenciar 30 días** oculta la señal y
 * la devuelve a la bandeja al vencer; **recordar en N días** hace lo mismo y
 * además deja un aviso ese día en la campana. Son distintas de «Descartar»,
 * que no caduca, y por eso no comparten botón.
 *
 * Los botones con texto no llevan icono (la regla de la consola): el texto ya
 * dice la acción, y «Abrir oportunidad» no sale de TenderFlow, así que tampoco
 * lleva la flecha de salida. Sin degradado en la acción principal: primario
 * plano, como cualquier otro `Button`.
 */

/** Plazo de «silenciar», el que fija el plan (F5.6). */
const DIAS_SILENCIO = 30;

/** Plazos ofrecidos para el recordatorio. El backend admite de 1 a 365. */
const PLAZOS_RECORDATORIO = [3, 7, 14, 30] as const;
export function InspectorAcciones({
  tender,
  opening,
  onFollowed,
  onDismiss,
  onAplazar,
  onOpenPursuit,
  descarte,
}: {
  descarte: Descarte;
  tender: RadarTender;
  opening: boolean;
  /** Tras alternar «Seguir», con el estado nuevo. */
  onFollowed: (ahoraSigue: boolean) => void;
  onDismiss: () => void;
  onAplazar: (accion: AccionAplazar, dias: number) => void;
  onOpenPursuit: () => void;
}) {
  const [plazo, setPlazo] = React.useState<number>(7);
  const selectId = React.useId();
  const anuncio = urlHttp(tender.url);

  return (
    <div data-slot="radar-inspector-acciones" className="border-divider bg-card flex-none border-t">
      {/* A 11 px y sin iconos: a 12 px la fila cabía en Windows con 4 px de
          aire, pero no en el Chromium de Linux del E2E, que redondea el avance de
          cada glifo a píxel entero y la ensanchaba unos 6 px. Por eso no son
          `Button size="sm"` (12 px). */}
      <div
        role="group"
        aria-label="Más tarde"
        className="border-divider-subtle text-tf-micro flex flex-wrap items-center gap-[7px] border-b px-4.5 py-2"
      >
        <button
          type="button"
          onClick={() => onAplazar("silenciar", DIAS_SILENCIO)}
          className="tf-pressable border-border text-muted-foreground hover:text-foreground inline-flex h-7 items-center rounded-md border px-2.5 font-medium"
        >
          Silenciar {DIAS_SILENCIO} días
        </button>
        {/* `ml-auto` y no un hueco `flex-1`: con `gap`, el hueco cuenta como un
            hijo más y suma 7 px aunque mida 0. «Posponer» caía solo a una
            segunda línea, lejos de su plazo. Y el plazo va con su botón: si algún
            día no caben, baja el grupo entero. */}
        <div className="ml-auto flex items-center gap-[7px]">
          <label htmlFor={selectId} className="text-muted-foreground">
            Recordar en
          </label>
          <select
            id={selectId}
            value={plazo}
            onChange={(event) => setPlazo(Number(event.target.value))}
            // `text-campo` en móvil: a 11 px iOS hace zoom al enfocarlo.
            className="border-border bg-card text-campo md:text-tf-micro h-7 rounded-md border px-1.5"
          >
            {PLAZOS_RECORDATORIO.map((dias) => (
              <option key={dias} value={dias}>
                {dias} días
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => onAplazar("posponer", plazo)}
            className="tf-pressable border-border text-muted-foreground hover:text-foreground inline-flex h-7 items-center rounded-md border px-2.5 font-medium"
          >
            Posponer
          </button>
        </div>
      </div>
      <div className="flex flex-col gap-[7px] px-4.5 py-3">
        <div className="flex items-center gap-[7px]">
          <div className="flex flex-none">
            <button
              type="button"
              onClick={onDismiss}
              className="tf-pressable border-border text-tf-body text-muted-foreground hover:border-destructive/50 hover:text-destructive h-8.5 flex-none rounded-md border px-3 font-medium not-last:rounded-r-none"
            >
              Descartar
            </button>
            {/* La `key` cierra el formulario al cambiar de señal: lo escrito era de la otra. */}
            <DescarteConMotivoBoton key={tender.id_externo} tender={tender} descarte={descarte} />
          </div>
          {/* El control único (ADR-031 §C). Nombre accesible = el texto visible,
              como antes: «Seguir» / «Siguiendo». */}
          <SeguirBoton
            targetType="licitacion"
            targetId={tender.id_externo}
            icono="estrella"
            nombreAccesible="visible"
            clases={{
              base: "tf-pressable inline-flex h-8.5 flex-none items-center gap-1.5 rounded-md border px-3 text-tf-body font-medium",
              activo: "border-primary-line-strong bg-primary-soft text-primary",
              inactivo: "border-border text-muted-foreground hover:text-foreground",
            }}
            onAlternar={onFollowed}
          />
          {/* F2.8 — a la bandeja de comparación, que sigue abierta al pasar a la
              watchlist o a Detalle. */}
          <CompararBoton
            id={tender.id_externo}
            titulo={tender.titulo}
            className="tf-pressable border-border text-tf-body text-muted-foreground hover:text-foreground aria-pressed:border-primary-line-strong aria-pressed:bg-primary-soft aria-pressed:text-primary inline-flex h-8.5 flex-none items-center gap-1.5 rounded-md border px-3 font-medium"
          />
        </div>
        <div className="flex items-center gap-[7px]">
          <Button
            type="button"
            onClick={onOpenPursuit}
            disabled={opening}
            className="text-tf-body h-8.5 flex-1 gap-1.5 font-semibold [&_svg]:size-3.5"
          >
            {opening && <Loader2 className="animate-spin" aria-hidden="true" />}
            Abrir oportunidad
          </Button>
          {anuncio && (
            <a
              href={anuncio}
              target="_blank"
              rel="noreferrer"
              aria-label={`${fuenteLinkLabel(tender.fuente, anuncio)}${AVISO_PESTANA_NUEVA}`}
              className="tf-pressable border-border text-muted-foreground hover:text-foreground grid size-8.5 flex-none place-items-center rounded-md border"
            >
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
