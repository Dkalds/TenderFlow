"use client";

/**
 * Una señal en el inspector: **por qué está aquí** y los tres desenlaces.
 *
 * Una señal no es un compromiso todavía: es una regla del usuario que encontró
 * algo. Decir cuál la trajo es lo que convierte el triaje en una decisión
 * informada —y lo que permite corregir la regla en vez de descartar a mano lo
 * mismo cada semana.
 *
 * Posponer sale del mismo triaje que el Radar (`accion: "posponer"` con días),
 * así que la señal vuelve sola en vez de desaparecer para siempre.
 */

import { DIAS_POSPONER } from "@/lib/radar-alertas";
import { EMPTY, truncate } from "@/lib/utils";
import { SectionTitle } from "@/components/console/panel";
import { abrirFicha } from "@/components/ficha/enlace-ficha";
import { Button } from "@/components/ui/button";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";

export function AgendaSenal({
  item,
  editable,
  onSeguir,
  onDescartar,
  onPosponer,
}: {
  item: PipelineAgendaItem;
  /** Falso con el rol de solo lectura: la señal se lee, no se tría. */
  editable: boolean;
  onSeguir: () => void;
  onDescartar: () => void;
  onPosponer: () => void;
}) {
  return (
    <div>
      <SectionTitle>Por qué está en la bandeja</SectionTitle>
      <p className="text-tf-body">
        {item.rule_nombre ? (
          <>
            La trajo tu regla <strong className="font-semibold">«{truncate(item.rule_nombre, 48)}»</strong> de Mi
            Watchlist, y todavía no la has triado.
          </>
        ) : (
          <>Coincide con una de tus reglas de Mi Watchlist y todavía no la has triado. {EMPTY}</>
        )}
      </p>

      {editable ? (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          <Button type="button" size="sm" onClick={onSeguir} className="w-full">
            Abrir oportunidad
          </Button>
          <Button type="button" variant="outline" size="sm" onClick={onPosponer} className="text-muted-foreground">
            Posponer {DIAS_POSPONER} días
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onDescartar}
            className="text-muted-foreground hover:text-destructive"
          >
            Descartar
          </Button>
        </div>
      ) : (
        <Button type="button" size="sm" onClick={() => abrirFicha(item.licitacion_id)} className="mt-2.5 w-full">
          Abrir ficha
        </Button>
      )}
    </div>
  );
}
