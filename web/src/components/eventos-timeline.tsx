"use client";

import * as React from "react";
import { ArrowRight, ChevronUp } from "lucide-react";
import { useEventosLicitacion, type EventoDeLicitacion } from "@/hooks/use-eventos-licitacion";
import { PanelEmpty, PanelError } from "@/components/console/panel";
import {
  cambioLegible,
  detalleDelEvento,
  pasosDelExpediente,
  type Paso,
  type PasoEvento,
} from "@/components/ficha/ficha-cronologia";
import type { FechasDelExpediente, Hito } from "@/components/ficha/ficha-fechas";
import { tonoPlazo } from "@/components/pursuits/pursuit-presenters";
import { Skeleton } from "@/components/ui/skeleton";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { cn, formatCurrency, formatFechaExpediente } from "@/lib/utils";

/**
 * El vocabulario de `contrato_eventos.tipo`, exportado porque lo comparten las
 * dos pantallas que leen esa tabla: esta cronología de la ficha de licitación
 * y la del contrato en Oportunidades › Cartera. Dos mapas para una sola
 * columna de la API acaban dando dos nombres al mismo hecho.
 */
export const TIPO_EVENTO_LABELS: Record<string, string> = {
  publicacion: "Publicación",
  adjudicacion: "Adjudicación",
  formalizacion: "Formalización",
  modificacion: "Modificación",
  prorroga: "Prórroga",
  anulacion: "Anulación",
  cambio_estado: "Cambio de estado",
  recurso: "Recurso",
};

/** Un tono por familia de hecho; lo que no altera el contrato va en el verde del recorrido. */
const PUNTO_EVENTO: Record<string, string> = {
  adjudicacion: "bg-info",
  formalizacion: "bg-info",
  modificacion: "bg-warning",
  prorroga: "bg-warning",
  anulacion: "bg-destructive",
  recurso: "bg-destructive",
};

const PUNTO_LIMITE: Partial<Record<NonNullable<Hito["banda"]>, string>> = {
  critico: "bg-[hsl(var(--urgency-critical))]",
  alto: "bg-[hsl(var(--urgency-high))]",
};

/** Lo ocurrido que se ve sin pedirlo; una de cada diez licitaciones pasa de nueve eventos. */
const PASADOS_VISIBLES = 5;

type LicitacionConFechas = Pick<LicitacionDetail, "id_externo"> &
  Partial<Pick<LicitacionDetail, "titulo" | "duracion_unidad">> &
  FechasDelExpediente;

/**
 * La cronología del expediente en una línea vertical: publicación, cada cambio
 * que registró la fuente, «hoy» y lo que está por venir. Lo recorrido va en
 * verde y lo pendiente en gris, así que se ve de un vistazo en qué punto está.
 */
export function EventosTimeline({ licitacion: l }: { licitacion: LicitacionConFechas }) {
  const { data, isLoading, error, refetch } = useEventosLicitacion(l.id_externo);
  const [entera, setEntera] = React.useState(false);

  if (isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-5 w-3/4" />
        <Skeleton className="h-5 w-2/3" />
        <Skeleton className="h-5 w-3/4" />
        <Skeleton className="h-5 w-1/2" />
      </div>
    );
  }

  const eventos = data?.items ?? [];
  const pasos = pasosDelExpediente(l, eventos);
  const hoy = pasos.findIndex((paso) => paso.tipo === "hito" && paso.hito.clave === "hoy");
  // Ocultar un solo paso no ahorra nada: el botón ocupa lo mismo.
  const ocultos = entera || hoy <= PASADOS_VISIBLES + 1 ? 0 : hoy - PASADOS_VISIBLES;
  const visibles = pasos.slice(ocultos);

  return (
    <div className="flex flex-col gap-2">
      {error ? (
        <PanelError
          variant="inline"
          className="py-0"
          title="No se pudieron cargar los cambios del expediente"
          error={error}
          onRetry={() => void refetch()}
        />
      ) : pasos.length === 0 ? (
        <PanelEmpty
          size="sm"
          className="py-0"
          title="Sin eventos registrados"
          hint="No consta ninguna fecha, modificación, prórroga ni recurso de este contrato."
        />
      ) : null}
      {ocultos > 0 && (
        <button
          type="button"
          onClick={() => setEntera(true)}
          className="text-tf-meta text-primary hover:text-foreground inline-flex items-center gap-1 self-start rounded-sm font-medium transition-colors"
        >
          <ChevronUp className="size-3.5" aria-hidden="true" />
          Ver los {ocultos} anteriores
        </button>
      )}
      {visibles.length > 0 && (
        <ol aria-label="Cronología del expediente">
          {visibles.map((paso, i) => (
            <FilaPaso
              key={paso.tipo === "hito" ? paso.hito.clave : `${paso.evento.fecha}-${paso.evento.tipo}-${i}`}
              paso={paso}
              // El tramo que baja de un paso está recorrido si queda por encima de «hoy».
              recorrido={i + ocultos < hoy}
              ultimo={i === visibles.length - 1}
              licitacion={l}
            />
          ))}
        </ol>
      )}
      {!error && pasos.length > 0 && !pasos.some((paso) => paso.tipo === "evento") && (
        <p className="text-tf-meta text-muted-foreground">No consta ningún cambio en el expediente.</p>
      )}
    </div>
  );
}

function clasePunto(paso: Paso): string {
  if (paso.tipo === "evento") return PUNTO_EVENTO[paso.evento.tipo] ?? "bg-primary";
  const { clave, banda, pasado } = paso.hito;
  if (clave === "hoy") return "border-2 border-primary bg-card";
  const urgente = clave === "limite" && banda ? PUNTO_LIMITE[banda] : undefined;
  return urgente ?? (pasado ? "bg-primary" : "border-2 border-muted-foreground/50 bg-card");
}

function FilaPaso({
  paso,
  recorrido,
  ultimo,
  licitacion: l,
}: {
  paso: Paso;
  recorrido: boolean;
  ultimo: boolean;
  licitacion: LicitacionConFechas;
}) {
  const esHoy = paso.tipo === "hito" && paso.hito.clave === "hoy";
  return (
    <li className="grid grid-cols-[5.75rem_0.75rem_minmax(0,1fr)] gap-x-3" aria-current={esHoy ? "date" : undefined}>
      <span className={cn("tf-tnum text-tf-meta pt-px text-right", esHoy ? "text-primary" : "text-muted-foreground")}>
        {formatFechaExpediente(paso.tipo === "hito" ? paso.hito.fecha : paso.evento.fecha)}
      </span>
      <span aria-hidden="true" className="relative flex justify-center">
        {!ultimo && <span className={cn("absolute top-3 -bottom-1 w-0.5", recorrido ? "bg-primary" : "bg-border")} />}
        <span className={cn("relative mt-1 size-2.5 rounded-full", clasePunto(paso))} />
      </span>
      <div className={cn("min-w-0", !ultimo && "pb-3")}>
        {paso.tipo === "evento" ? <CuerpoEvento paso={paso} licitacion={l} /> : <CuerpoHito hito={paso.hito} />}
      </div>
    </li>
  );
}

function CuerpoHito({ hito }: { hito: Hito }) {
  if (hito.clave === "hoy") {
    return (
      <p className="text-tf-body text-primary flex items-center gap-3 font-semibold">
        {hito.etiqueta}
        <span aria-hidden="true" className="bg-primary-line h-px flex-1" />
      </p>
    );
  }
  return (
    <p className="text-tf-body flex flex-wrap items-baseline gap-x-2">
      <span className={hito.pasado ? "font-medium" : "text-foreground"}>{hito.etiqueta}</span>
      {hito.plazo && hito.banda && (
        <span className={cn("text-tf-meta font-medium", tonoPlazo({ banda: hito.banda }, "text-muted-foreground"))}>
          {hito.plazo}
        </span>
      )}
    </p>
  );
}

function CuerpoEvento({ paso: { evento }, licitacion: l }: { paso: PasoEvento; licitacion: LicitacionConFechas }) {
  const cambio = cambioLegible(evento, l.duracion_unidad);
  const detalle = detalleDelEvento(evento, l.titulo);
  return (
    <>
      <p className="text-tf-body flex flex-wrap items-baseline gap-x-2">
        <span className="font-medium">{TIPO_EVENTO_LABELS[evento.tipo] ?? evento.tipo}</span>
        <Variacion evento={evento} />
      </p>
      {cambio && (
        <p className="tf-tnum text-tf-meta text-muted-foreground flex flex-wrap items-center gap-x-1.5">
          <span>{cambio.campo}:</span>
          <span>{cambio.antes}</span>
          <ArrowRight className="size-3" aria-hidden="true" />
          <span className="sr-only">pasa a</span>
          <span className="text-foreground">{cambio.despues}</span>
        </p>
      )}
      {detalle && <p className="text-tf-meta text-muted-foreground text-pretty">{detalle}</p>}
    </>
  );
}

/** Cuánto sube o baja el contrato; en la adjudicación es su importe, no una variación. */
function Variacion({ evento: { tipo, importe_delta: delta } }: { evento: EventoDeLicitacion }) {
  if (delta == null) return null;
  if (tipo === "adjudicacion") return <span className="tf-tnum text-tf-meta font-medium">{formatCurrency(delta)}</span>;
  if (delta === 0) return null;
  return (
    <span className={cn("tf-tnum text-tf-meta font-medium", delta > 0 ? "text-success" : "text-destructive")}>
      {delta > 0 ? "+" : ""}
      {formatCurrency(delta)}
    </span>
  );
}
