"use client";

import * as React from "react";
import { ExternalLink } from "lucide-react";
import { SectionTitle } from "@/components/console/panel";
import { EventosTimeline } from "@/components/eventos-timeline";
import { ResolucionesBlock } from "@/components/resoluciones-block";
import { ScoreDesglose } from "@/components/score-desglose";
import { TextoRecortable } from "@/components/ficha/texto-recortable";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { frasesDelDesglose } from "@/lib/desglose-score";
import { fuenteLinkLabel } from "@/lib/fuentes";
import { esResumenDeMetadatos, type LicitacionDetail } from "@/lib/licitacion-detail";
import { urlHttp } from "@/lib/url-http";
import { cn, formatFechaExpediente, formatNumber } from "@/lib/utils";

/**
 * Secciones de la ficha que el inspector y la ficha completa pintan igual.
 * Cada una trae su título y sabe callarse cuando no tiene nada que decir.
 */

/**
 * Dónde vive cada cosa, con los mismos nombres y en el mismo orden en las
 * pestañas del inspector y en el índice de la ficha completa.
 */
export const APARTADOS_DE_FICHA = [
  { key: "resumen", label: "Resumen" },
  { key: "requisitos", label: "Requisitos" },
  { key: "guion", label: "Guion" },
  { key: "competencia", label: "Competencia" },
  { key: "documentos", label: "Documentos" },
] as const;

/**
 * Los bloques traen su título como rótulo de 13 px en gris, que es lo suyo
 * dentro de un panel ajeno. En la ficha cada uno es una sección: su `h3` sube
 * al tamaño de `PanelTitle` y los `h4` quedan como rótulos por debajo.
 */
export const TITULOS_DE_SECCION = "[&_h3]:text-tf-lede [&_h3]:text-foreground";

/**
 * Algunos bloques nacieron para apilarse y traen su margen (`mt-6`, `mb-6`).
 * Dentro de una sección es un hueco: se anula en el primero y en el último. Si
 * no pintan nada, tampoco queda el contenedor vacío.
 */
export const SIN_MARGEN_PROPIO = "empty:hidden [&>*:first-child]:mt-0 [&>*:last-child]:mb-0";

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
      <ScoreDesglose
        desglose={l.score_desglose}
        pesos={l.score_pesos}
        explicacion={frasesDelDesglose(l.score_explicacion)}
      />
    </section>
  );
}

export function FichaDescripcion({
  licitacion: l,
  recortar = false,
}: {
  licitacion: LicitacionDetail;
  /** En el inspector: tres líneas y «Leer completo». */
  recortar?: boolean;
}) {
  const id = React.useId();
  const descripcion = l.descripcion && !esResumenDeMetadatos(l.descripcion) ? l.descripcion : null;
  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Descripción
      </SectionTitle>
      <TextoRecortable
        texto={descripcion ?? "Sin descripción aparte del título."}
        recortar={recortar}
        className="text-tf-body text-muted-foreground max-w-[75ch] leading-relaxed"
      />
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
 * Qué le ha pasado al expediente y qué viene: las fechas publicadas y los
 * cambios (prórrogas, modificaciones, adjudicación) en una sola línea. Va arriba
 * del todo, tras la puntuación: es lo que dice si el importe o la fecha límite
 * que acabas de leer vienen de una modificación. `EventosTimeline` trae su
 * propio estado de carga, de error y de vacío.
 */
export function FichaCronologia({ licitacion }: { licitacion: LicitacionDetail }) {
  const id = React.useId();
  return (
    <section aria-labelledby={id}>
      <SectionTitle as="h3" id={id}>
        Cronología
      </SectionTitle>
      <EventosTimeline licitacion={licitacion} />
    </section>
  );
}

/**
 * Resoluciones del TACRC, el vacío que dice que no consta ninguna o el fallo
 * de la consulta: los tres estados los pinta `ResolucionesBlock`.
 */
export function FichaRecursos({ licitacionId }: { licitacionId: string }) {
  return (
    <div className={SIN_MARGEN_PROPIO}>
      <ResolucionesBlock licitacionId={licitacionId} />
    </div>
  );
}
