"use client";

import * as React from "react";
import { ExternalLink } from "lucide-react";
import { SectionTitle } from "@/components/console/panel";
import { EventosTimeline } from "@/components/eventos-timeline";
import { ResolucionesBlock } from "@/components/resoluciones-block";
import { ScoreDesglose } from "@/components/score-desglose";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { fuenteLinkLabel } from "@/lib/fuentes";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { urlHttp } from "@/lib/url-http";
import { cn, formatFechaExpediente, formatNumber } from "@/lib/utils";

/**
 * Secciones de la ficha que el inspector y la ficha completa pintan igual.
 * Cada una trae su título y sabe callarse cuando no tiene nada que decir.
 */

/**
 * De qué está hecha la puntuación. Las barras son las del Radar
 * (`ScoreDesglose`): mismas etiquetas y mismo orden de dimensiones en las dos
 * pantallas. Los avisos no se repiten aquí: ya van en la cabecera.
 */
export function FichaPuntuacion({ licitacion: l }: { licitacion: LicitacionDetail }) {
  const id = React.useId();
  if (l.score == null) return null;
  return (
    <section aria-labelledby={id}>
      <SectionTitle
        as="h3"
        id={id}
        hint={
          <>
            <span className="tf-tnum text-foreground font-semibold">
              {formatNumber(l.score, "es-ES", { decimales: 1 })}
            </span>{" "}
            sobre 100
          </>
        }
      >
        Desglose de la puntuación
      </SectionTitle>
      <ScoreDesglose desglose={l.score_desglose} pesos={l.score_pesos} />
    </section>
  );
}

/** Por encima de esto, el inspector recorta la descripción a cuatro líneas. */
const DESCRIPCION_LARGA = 320;

export function FichaDescripcion({
  licitacion: l,
  recortar = false,
}: {
  licitacion: LicitacionDetail;
  /** En el inspector: cuatro líneas y «Leer completa». */
  recortar?: boolean;
}) {
  const id = React.useId();
  const [abierta, setAbierta] = React.useState(false);
  const larga = recortar && (l.descripcion?.length ?? 0) > DESCRIPCION_LARGA;
  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Descripción
      </SectionTitle>
      <p
        className={cn(
          "text-tf-body text-muted-foreground leading-relaxed text-pretty whitespace-pre-wrap",
          larga && !abierta && "line-clamp-4",
        )}
      >
        {l.descripcion || "Sin descripción aparte del título."}
      </p>
      {larga && (
        <button
          type="button"
          aria-expanded={abierta}
          onClick={() => setAbierta((valor) => !valor)}
          className="text-tf-meta text-primary hover:text-foreground mt-1 rounded-sm font-medium transition-colors"
        >
          {abierta ? "Mostrar menos" : "Leer completa"}
        </button>
      )}
    </section>
  );
}

/**
 * El enlace al portal de origen, rotulado con el nombre de la fuente, y cuándo
 * cambió el anuncio por última vez allí: lo que se lee en la ficha es tan
 * fresco como esa fecha.
 */
export function FichaFuente({ licitacion: l, className }: { licitacion: LicitacionDetail; className?: string }) {
  const enlace = urlHttp(l.url);
  if (!enlace) return null;
  return (
    <p className={cn("flex flex-wrap items-baseline gap-x-2 gap-y-0.5", className)}>
      <a
        href={enlace}
        target="_blank"
        rel="noopener noreferrer"
        className="text-tf-body inline-flex items-center gap-1.5 font-medium"
      >
        {fuenteLinkLabel(l.fuente, enlace)} <ExternalLink className="h-3 w-3" aria-hidden="true" />
        <AvisoPestanaNueva />
      </a>
      {l.fecha_actualizacion_fuente && (
        <span className="text-tf-meta text-muted-foreground">
          Actualizado en la fuente el {formatFechaExpediente(l.fecha_actualizacion_fuente)}
        </span>
      )}
    </p>
  );
}

/**
 * Qué le ha pasado al expediente: modificaciones, prórrogas, adjudicación. Va
 * junto a los campos y no en su propia pestaña: es lo que dice si el importe o
 * la fecha límite que acabas de leer vienen de una modificación.
 * `EventosTimeline` trae su propio estado de carga, de error y de vacío.
 */
export function FichaEventos({ licitacionId }: { licitacionId: string }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Eventos
      </SectionTitle>
      <EventosTimeline licitacionId={licitacionId} />
    </section>
  );
}

/**
 * Resoluciones del TACRC, el vacío que dice que no consta ninguna o el fallo
 * de la consulta: los tres estados los pinta `ResolucionesBlock`. Antes un
 * fallo caía aquí en «Sin recursos registrados».
 */
export function FichaRecursos({ licitacionId, className }: { licitacionId: string; className?: string }) {
  return (
    <div className={cn("[&>*:first-child]:mt-0", className)}>
      <ResolucionesBlock licitacionId={licitacionId} />
    </div>
  );
}
