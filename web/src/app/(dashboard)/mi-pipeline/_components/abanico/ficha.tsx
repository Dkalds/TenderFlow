"use client";

/**
 * Un compromiso dentro de una tira abierta: entero (`Ficha`) o en una línea
 * (`FilaCompromiso`), que al pulsarla pasa a ficha. Dentro de la ficha de una
 * oferta van las tareas y los plazos del pliego que cuelgan de ella ese día.
 *
 * La acción es la que ya decide `agenda-accion.tsx`; aquí solo se elige su
 * aspecto. Lo demás que se puede hacer está en la oportunidad, a la que enlaza
 * el título.
 */

import * as React from "react";
import Link from "next/link";
import type { ButtonProps } from "@/components/ui/button";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { statusLabel } from "@/components/pursuits/pursuit-presenters";
import { type PipelineAgendaItem, PURSUIT_STATUSES } from "@/hooks/use-pursuits";
import { cn, formatCompactCurrency } from "@/lib/utils";
import type { Agenda } from "../../_hooks/use-agenda";
import { accionesDe } from "../agenda/acciones-fila";
import { AgendaAccion } from "../agenda/agenda-accion";
import { claveDe, destinoDe } from "../agenda/agenda-meta";
import { importeDe, origenDelHito, tituloDe } from "../agenda/agenda-texto";
import { detalleDe, marcaDe } from "./abanico-texto";
import type { Compromiso } from "./abanico-tiras";
import { DibujoMarca } from "./marca";

/** Las cinco fases con trabajo por delante; las que siguen son el final. */
const FASES = PURSUIT_STATUSES.slice(0, 5);

function Fase({ status }: { status: NonNullable<PipelineAgendaItem["status"]> }) {
  const llega = (FASES as readonly string[]).indexOf(status);
  return (
    <span className="flex flex-col gap-1">
      {llega >= 0 && (
        <span aria-hidden="true" className="flex gap-0.5">
          {FASES.map((fase, indice) => (
            <span key={fase} className={cn("h-1.5 w-4 rounded-xs", indice <= llega ? "bg-primary" : "bg-muted")} />
          ))}
        </span>
      )}
      <span className="text-tf-micro text-muted-foreground">{statusLabel(status)}</span>
    </span>
  );
}

function Titulo({ item }: { item: PipelineAgendaItem }) {
  return item.kind === "tarea" || item.hito ? (
    tituloDe(item)
  ) : (
    <TituloLicitacion titulo={tituloDe(item)} unaLinea="siempre" />
  );
}

export function Ficha({
  compromiso: { item, cuelgan },
  agenda,
  cuando,
  variante,
  ahora,
  enfocar = false,
}: {
  compromiso: Compromiso;
  agenda: Agenda;
  /** El momento que la tira no dice ya: la hora, o el día si junta varios. */
  cuando?: string | null;
  /** Sólido en la primera ficha de la tira y con borde en las demás: así una sola manda. */
  variante: ButtonProps["variant"];
  ahora: Date;
  /** La que se acaba de desplegar desde su fila recoge el foco que la fila perdió. */
  enfocar?: boolean;
}) {
  const titulo = React.useRef<HTMLAnchorElement>(null);
  React.useEffect(() => {
    if (enfocar) titulo.current?.focus();
  }, [enfocar]);
  const id = React.useId();
  const importe = importeDe(item);

  const acciones = (uno: PipelineAgendaItem, enFicha: ButtonProps["variant"]) => (
    <AgendaAccion
      item={uno}
      filtro={agenda.filtro}
      enFicha={enFicha}
      // El editor de la acción escrita a mano está en la oportunidad.
      acciones={accionesDe(agenda, uno, () => agenda.leer(uno))}
    />
  );

  return (
    <article
      aria-labelledby={id}
      className="border-divider bg-card text-card-foreground flex flex-col gap-3 rounded-md border p-3.5"
    >
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 id={id} className="text-tf-lede line-clamp-2 font-semibold text-pretty">
            <Link ref={titulo} href={destinoDe(item)} className="hover:text-primary rounded-sm hover:underline">
              <Titulo item={item} />
            </Link>
          </h2>
          <p className="text-tf-meta text-muted-foreground mt-0.5 line-clamp-2">{detalleDe(item, ahora).join(" · ")}</p>
        </div>
        {/* El importe es de la licitación: una vez, en su ficha, y no en cada tarea suya. */}
        {importe != null && item.kind !== "tarea" && !item.hito && (
          <span className="tf-tnum font-display text-tf-lede font-semibold whitespace-nowrap">
            {formatCompactCurrency(importe)}
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          {item.kind === "pursuit" && item.status && <Fase status={item.status} />}
          {marcaDe(item) === "sin_decidir" && (
            <span className="bg-sol text-sol-foreground text-tf-micro rounded-sm px-1.5 py-0.5 font-medium">
              Sin decidir
            </span>
          )}
          {cuando && <span className="text-tf-meta font-medium">{cuando}</span>}
        </div>
        <span className="ml-auto flex flex-none">{acciones(item, variante)}</span>
      </div>
      {cuelgan.length > 0 && (
        <ul className="border-divider divide-divider-subtle flex flex-col divide-y border-t">
          {cuelgan.map((suyo) => (
            <li key={claveDe(suyo)} className="flex items-center gap-2 pt-2.5 not-last:pb-2.5">
              <DibujoMarca marca="tarea" />
              <span className="text-tf-meta min-w-0 flex-1">
                <span className="line-clamp-2 font-medium">{tituloDe(suyo)}</span>
                {suyo.hito && <span className="text-muted-foreground line-clamp-2">{origenDelHito(suyo.hito)}</span>}
              </span>
              <span className="flex flex-none">{acciones(suyo, "quiet")}</span>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

/** Lo que cuelga de una oferta donde su ficha no se ve: sin esto, esas tareas no salen en ningún sitio. */
export function YCuelgan({ cuelgan: { length: n } }: Pick<Compromiso, "cuelgan">) {
  if (n === 0) return null;
  return (
    <span className="text-tf-meta flex-none font-semibold">
      +{n}
      <span className="sr-only"> {n === 1 ? "tarea o plazo" : "tareas o plazos"}</span>
    </span>
  );
}

export function FilaCompromiso({
  compromiso: { item, cuelgan },
  cuando,
  onAbrir,
}: {
  compromiso: Compromiso;
  cuando: string | null;
  onAbrir: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onAbrir}
      className="border-divider bg-card text-card-foreground hover:border-input text-tf-meta flex min-h-9 w-full items-center gap-2 rounded-md border px-3.5 py-1.5 text-left transition-colors max-md:min-h-11"
    >
      <DibujoMarca marca={marcaDe(item)} importe={importeDe(item)} />
      <span className="min-w-0 flex-1 truncate font-medium">
        <Titulo item={item} />
      </span>
      <YCuelgan cuelgan={cuelgan} />
      {cuando && <span className="text-muted-foreground flex-none">{cuando}</span>}
    </button>
  );
}
