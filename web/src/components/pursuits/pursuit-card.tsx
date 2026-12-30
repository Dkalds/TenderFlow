"use client";

import Link from "next/link";
import { EtiquetaChips } from "@/components/etiquetas/etiqueta-chips";
import { PursuitCommentsButton } from "@/components/pursuits/pursuit-comments-button";
import {
  ChipPlazo,
  PursuitLoteBadge,
  PursuitStatusBadge,
  cuandoToca,
  iniciales,
  loteEtiqueta,
  plazoVisual,
} from "@/components/pursuits/pursuit-presenters";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { Pista } from "@/components/ui/pista";
import { adjudicacionEnLinea } from "@/lib/adjudicacion-prevista";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { cn, formatCompactCurrency, formatDate } from "@/lib/utils";
import type { EtiquetaAplicada } from "@/hooks/use-etiquetas";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";

/**
 * La tarjeta del tablero.
 *
 * Cinco decisiones que conviene no deshacer sin motivo:
 *
 * 1. **El plazo abre la tarjeta.** Es lo que ordena la columna y lo que decide
 *    qué se atiende hoy; al pie, detrás de una barra, había que buscarlo.
 *    Entregada la oferta deja de contar: en su sitio va cuándo se espera la
 *    adjudicación.
 * 2. **El color es solo informativo.** Lo llevan el plazo de la última semana
 *    y la próxima acción que vence. Una tarjeta con
 *    rojo es una tarjeta que vence: ni el avatar ni el importe se tiñen.
 * 3. **El órgano va antes que el título.** Los títulos de un mismo servicio se
 *    parecen entre sí; de quién es lo que separa una tarjeta de la de al lado.
 * 4. **El importe dice qué es.** Con oferta, la oferta; sin ella, el de
 *    licitación, que es el que suman las métricas del pipeline. Solo si tampoco
 *    se publicó se dice que falta.
 * 5. **El estado no se repite.** Lo dice la columna. El badge sólo aparece en
 *    «Cerradas», donde tres resultados distintos comparten columna.
 *
 * `enExpediente` lo pone el tablero cuando la tarjeta ya va debajo de la
 * cabecera de su expediente: repetir ahí el título tres veces seguidas
 * convierte el grupo en ruido, y lo que distingue a esas tarjetas es el lote.
 */
export function PursuitCard({
  pursuit,
  enExpediente = false,
  etiquetas,
  acciones,
  arrastrando = false,
  onArrastrar,
  onSoltar,
}: {
  pursuit: Pursuit;
  enExpediente?: boolean;
  /** F1.6 — etiquetas de la organización sobre esta oportunidad, si las hay. */
  etiquetas?: readonly EtiquetaAplicada[];
  /**
   * El menú de «Mover a». Llega como slot y no importado aquí porque la tabla
   * de fases es de la pantalla del tablero, no de la tarjeta, que no tiene por
   * qué conocer el flujo de fases.
   */
  acciones?: React.ReactNode;
  arrastrando?: boolean;
  onArrastrar?: (pursuit: Pursuit) => void;
  onSoltar?: () => void;
}) {
  const lote = loteEtiqueta(pursuit);
  const titulo = enExpediente && lote ? lote : (pursuit.tender_title ?? `Licitación ${pursuit.licitacion_id}`);

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- los manejadores son los del arrastre, un atajo de puntero: el teclado mueve la tarjeta por el menú que llega en `acciones`, y el enlace del título la abre
    <article
      draggable={Boolean(onArrastrar)}
      onDragStart={(event) => {
        // El id viaja en el propio evento además del estado de React: sin
        // `setData` Firefox no inicia el arrastre.
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", String(pursuit.id));
        onArrastrar?.(pursuit);
      }}
      onDragEnd={() => onSoltar?.()}
      className={cn(
        "group border-divider bg-card flex flex-col gap-2 rounded-xl border p-3 transition-colors",
        onArrastrar && "cursor-grab active:cursor-grabbing",
        // Hover solo de borde: la sombra es de las capas flotantes, no de una
        // tarjeta que se ve decenas de veces al día.
        "hover:border-primary-line",
        arrastrando && "opacity-45",
      )}
    >
      <div className="flex min-h-5 items-start justify-between gap-1.5">
        <PrimeraLinea pursuit={pursuit} />
        {acciones ? <div className="-mt-0.5 -mr-1 flex-none">{acciones}</div> : null}
      </div>

      {/* La pista va en el texto y no en el enlace: con el foco se abriría y el
          lector diría el título dos veces. */}
      <div className="min-w-0">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="text-tf-body min-w-0 flex-1 truncate font-semibold">
            {pursuit.tender_organo ?? `Referencia ${pursuit.licitacion_id}`}
          </span>
          {!enExpediente && lote ? <PursuitLoteBadge pursuit={pursuit} /> : null}
        </div>
        <Link
          href={`/oportunidades/${pursuit.id}`}
          className="hover:text-primary text-tf-meta text-foreground mt-0.5 block hover:underline"
        >
          <Pista contenido={titulo}>
            <span className="line-clamp-2">
              <TituloLicitacion titulo={titulo} />
            </span>
          </Pista>
        </Link>
      </div>

      <Importe pursuit={pursuit} />

      {pursuit.next_action ? (
        <PursuitProximaAccion accion={pursuit.next_action} vence={pursuit.next_action_due} />
      ) : null}

      <EtiquetaChips etiquetas={etiquetas} />

      <div className="flex items-center gap-1.5">
        <span
          className={cn(
            "text-tf-micro text-muted-foreground grid h-5 w-5 flex-none place-items-center rounded-full font-semibold",
            pursuit.responsible_name ? "bg-muted" : "border-divider border border-dashed",
          )}
          aria-hidden="true"
        >
          {iniciales(pursuit.responsible_name)}
        </span>
        <span className="text-muted-foreground text-tf-micro min-w-0 flex-1 truncate">
          {pursuit.responsible_name ?? "Sin responsable"}
        </span>
        {/* Sin comentarios, con ratón el botón sale al acercarse: fijo, era el
            mismo icono en todas las tarjetas. */}
        <div
          className={cn(
            "-mr-1 flex-none",
            !pursuit.comments_count &&
              "transition-opacity pointer-fine:opacity-0 pointer-fine:group-hover:opacity-100 pointer-fine:focus-within:opacity-100",
          )}
        >
          <PursuitCommentsButton pursuit={pursuit} />
        </div>
      </div>
    </article>
  );
}

/** Lo que apremia en cada fase: el plazo, la adjudicación que se espera o el resultado. */
function PrimeraLinea({ pursuit }: { pursuit: Pursuit }) {
  if (esTerminal(pursuit.status)) return <PursuitStatusBadge status={pursuit.status} />;

  const neutra = "text-muted-foreground text-tf-micro pt-1 font-medium";
  if (pursuit.status === "submitted") {
    return (
      <p className={neutra}>
        {pursuit.expected_award
          ? adjudicacionEnLinea(pursuit.expected_award)
          : pursuit.submitted_at
            ? `Entregada el ${formatDate(pursuit.submitted_at)}`
            : "Entregada"}
      </p>
    );
  }

  const plazo = plazoVisual(pursuit.tender_deadline);
  if (!plazo) return <p className={neutra}>Sin fecha límite</p>;
  return <ChipPlazo plazo={plazo} />;
}

function Importe({ pursuit }: { pursuit: Pursuit }) {
  const cerrada = esTerminal(pursuit.status);
  const importe = cerrada ? pursuit.awarded_amount_eur : (pursuit.offer_price_eur ?? pursuit.tender_importe);

  if (importe == null) {
    // En una perdida o retirada lo que se busca es la causa, no «— adjudicado».
    if (!cerrada) return <p className="text-muted-foreground text-tf-meta">Sin importe publicado</p>;
    const motivo = pursuit.outcome_reason_code
      ? etiquetaMotivo(pursuit.outcome_reason_code)
      : pursuit.status === "won"
        ? "Sin importe"
        : "Sin motivo";
    return <p className="text-tf-body font-semibold">{motivo}</p>;
  }

  return (
    <div className="flex flex-wrap items-baseline gap-x-1.5">
      <span className="tf-tnum font-display text-tf-title font-semibold whitespace-nowrap">
        {formatCompactCurrency(importe)}
      </span>
      <span className="text-muted-foreground text-tf-micro whitespace-nowrap">
        {cerrada ? "adjudicado" : pursuit.offer_price_eur != null ? "oferta" : "licitación"}
      </span>
    </div>
  );
}

/**
 * Qué toca hacer y cuándo. El texto va entero: cortado a media frase obligaba a
 * abrir la ficha para saber lo único que la tarjeta pide hacer.
 */
function PursuitProximaAccion({ accion, vence }: { accion: string; vence?: string | null }) {
  const plazo = plazoVisual(vence);
  return (
    <div className="border-divider-subtle text-tf-micro flex items-baseline gap-2 border-t pt-1.5">
      <span className="min-w-0 flex-1 font-medium wrap-anywhere">{accion}</span>
      {plazo ? (
        <span
          className={cn(
            "tf-tnum flex-none font-semibold",
            plazo.dias <= 1 ? "text-[hsl(var(--urgency-critical))]" : "text-muted-foreground",
          )}
        >
          {cuandoToca(plazo.dias)}
        </span>
      ) : null}
    </div>
  );
}
