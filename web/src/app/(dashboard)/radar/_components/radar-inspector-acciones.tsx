"use client";

import * as React from "react";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { SeguirBoton } from "@/components/seguir-boton";
import { CompararBoton } from "@/components/pliego/comparar-boton";
import { Button } from "@/components/ui/button";
import { useRolActivo } from "@/hooks/use-organization";
import type { AccionAplazar, RadarTender } from "@/hooks/use-radar";
import { DescarteConMotivoBoton, type Descarte, yaDescartada } from "./radar-descarte-motivo";

/**
 * Barra de acciones del inspector, fija al pie, en dos filas con pesos
 * distintos: arriba la decisión (abrir la oportunidad, o verla si el equipo ya
 * la tiene; seguir; descartar), con caja; debajo lo que la aplaza (comparar, silenciar, posponer), en texto. El
 * anuncio original se abre desde la cabecera, junto a su expediente.
 *
 * La columna anclada mide 432 px: cada fila tiene que caber con sus etiquetas
 * más anchas («Siguiendo», «En comparación»). Lo vigila `e2e/responsive.spec.ts`.
 *
 * **Silenciar 30 días** oculta la señal y la devuelve a la bandeja al vencer;
 * **posponer N días** hace lo mismo y además deja un aviso ese día en la
 * campana. Son distintas de «Descartar», que no caduca, y por eso no comparten
 * botón.
 */

/** Plazo de «silenciar», el que fija el plan (F5.6). */
const DIAS_SILENCIO = 30;

/** Plazos ofrecidos para el recordatorio. El backend admite de 1 a 365. */
const PLAZOS_RECORDATORIO = [3, 7, 14, 30] as const;

/** Acción secundaria: texto sin caja, a 12 px para que las cuatro quepan en la columna. */
const SECUNDARIA =
  "tf-pressable text-tf-micro text-muted-foreground hover:bg-primary-hover hover:text-foreground inline-flex h-7 flex-none items-center gap-1 rounded-md px-2 font-medium whitespace-nowrap";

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
  // Con el rol de solo lectura quedan seguir, comparar y la oportunidad que el equipo ya tenga.
  const soloLee = useRolActivo() === "viewer";
  const fuera = yaDescartada(tender.id_externo, descarte);

  return (
    <div
      data-slot="radar-inspector-acciones"
      className="border-divider bg-card flex flex-none flex-col gap-1.5 border-t px-4.5 pt-3 pb-2"
    >
      <div className="flex items-center gap-1.5">
        {tender.pursuit_id != null ? (
          <Button asChild variant="outline" className="text-tf-body h-9 flex-1 px-3 font-semibold">
            <Link href={`/oportunidades/${tender.pursuit_id}`}>Ver oportunidad</Link>
          </Button>
        ) : soloLee ? null : (
          <Button
            type="button"
            onClick={onOpenPursuit}
            disabled={opening}
            className="text-tf-body h-9 flex-1 gap-1.5 px-3 font-semibold [&_svg]:size-3.5"
          >
            {opening && <Loader2 className="animate-spin" aria-hidden="true" />}
            Abrir oportunidad
          </Button>
        )}
        {/* El control único (ADR-031 §C). Nombre accesible = el texto visible,
            como antes: «Seguir» / «Siguiendo». */}
        <SeguirBoton
          targetType="licitacion"
          targetId={tender.id_externo}
          icono="estrella"
          nombreAccesible="visible"
          clases={{
            base: "tf-pressable inline-flex h-9 flex-none items-center gap-1.5 rounded-md border px-3 text-tf-body font-medium",
            activo: "border-primary-line-strong bg-primary-soft text-primary",
            inactivo: "border-border text-foreground hover:bg-primary-hover",
          }}
          onAlternar={onFollowed}
        />
        {soloLee ? null : !fuera ? (
          <div className="flex flex-none">
            <button
              type="button"
              onClick={onDismiss}
              className="tf-pressable border-border text-tf-body text-foreground hover:border-destructive/50 hover:text-destructive h-9 flex-none rounded-md border px-3 font-medium not-last:rounded-r-none"
            >
              Descartar
            </button>
            {/* La `key` cierra el formulario al cambiar de señal: lo escrito era de la otra. */}
            <DescarteConMotivoBoton key={tender.id_externo} tender={tender} descarte={descarte} />
          </div>
        ) : fuera.restaurar ? (
          <Button
            type="button"
            variant="outline"
            aria-label={fuera.boton}
            onClick={fuera.restaurar}
            className="text-tf-body h-9 flex-none px-3"
          >
            Restaurar
          </Button>
        ) : null}
      </div>
      {/* `-mx-2`: el texto de los botones sin caja se alinea con las cajas de arriba. */}
      <div className="-mx-2 flex items-center justify-between">
        {/* F2.8 — a la bandeja de comparación, que sigue abierta al pasar a la
            watchlist o a Detalle. */}
        <CompararBoton
          id={tender.id_externo}
          titulo={tender.titulo}
          className={`${SECUNDARIA} aria-pressed:text-primary`}
        />
        {fuera ? (
          <p className="text-tf-micro text-muted-foreground px-2">{fuera.texto}</p>
        ) : soloLee ? null : (
          <div role="group" aria-label="Más tarde" className="flex flex-none items-center">
            <button type="button" onClick={() => onAplazar("silenciar", DIAS_SILENCIO)} className={SECUNDARIA}>
              Silenciar {DIAS_SILENCIO} días
            </button>
            <button type="button" onClick={() => onAplazar("posponer", plazo)} className={SECUNDARIA}>
              Posponer
            </button>
            <label htmlFor={selectId} className="sr-only">
              Recordar en
            </label>
            <select
              id={selectId}
              value={plazo}
              onChange={(event) => setPlazo(Number(event.target.value))}
              // `text-campo` en móvil: a 12 px iOS hace zoom al enfocarlo.
              className="border-input bg-card text-campo md:text-tf-micro mr-2 h-7 rounded-md border px-1"
            >
              {PLAZOS_RECORDATORIO.map((dias) => (
                <option key={dias} value={dias}>
                  {dias} días
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
    </div>
  );
}
