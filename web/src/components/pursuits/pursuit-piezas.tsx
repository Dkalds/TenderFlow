"use client";

/** Las piezas con las que se dibuja una oportunidad: la loseta de la fecha, quién la lleva y lo que va tarde. */
import { CircleAlert } from "lucide-react";
import {
  cuandoToca,
  iniciales,
  plazoEnFrase,
  plazoVisual,
  PursuitStatusBadge,
} from "@/components/pursuits/pursuit-presenters";
import { Pista } from "@/components/ui/pista";
import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import { etiquetaMotivo } from "@/lib/motivos-perdida";
import { cn, daysLeft, diaISO, formatCompactCurrency, formatCurrency, formatDate, formatMonth } from "@/lib/utils";

const TONO_LOSETA = {
  /** Lo que espera por ti hoy: el amarillo del marco. */
  hoy: "bg-sol text-sol-foreground",
  cerca: "bg-warning/10 text-warning",
  pasado: "bg-destructive/10 text-destructive",
  neutro: "bg-secondary text-foreground",
} as const;

/** Un dato corto en un cuadro: el día y el mes, u «Hoy» y la hora. `frase` es lo que oye un lector de pantalla. */
export function Loseta({
  arriba,
  abajo,
  frase,
  tono = "neutro",
  grande = false,
}: {
  arriba: string;
  abajo?: string | null;
  frase: string;
  tono?: keyof typeof TONO_LOSETA;
  /** La de la ficha que se mira, no la de una fila. */
  grande?: boolean;
}) {
  return (
    <p
      className={cn(
        "grid flex-none place-content-center text-center",
        grande ? "size-20 rounded-xl" : "size-11 rounded-md",
        TONO_LOSETA[tono],
      )}
    >
      <span className="sr-only">{frase}</span>
      <span
        aria-hidden="true"
        className={cn("tf-tnum font-display leading-tight", grande ? "text-tf-hero" : "text-tf-lede")}
      >
        {arriba}
      </span>
      {abajo ? (
        <span
          aria-hidden="true"
          className={cn("tf-tnum leading-none font-medium", grande ? "text-tf-body" : "text-tf-micro")}
        >
          {abajo}
        </span>
      ) : null}
    </p>
  );
}

/** `2027-01-08…` → «8» y «ene», en el día del órgano. */
export function diaYMes(iso: string): { dia: string; mes: string } {
  const dia = iso.length > 10 ? diaISO(new Date(iso)) : iso;
  return { dia: String(Number(dia.slice(8))), mes: formatMonth(dia.slice(0, 7)) };
}

/** La loseta de un plazo de presentación: el día en que cierra, y en qué tono según lo que falte. */
export function LosetaFecha({
  fecha,
  cerrada = false,
  grande,
}: {
  fecha: string | null | undefined;
  /** Ya no pide nada (anulada, adjudicada, vencida en una lista): queda la fecha, sin cuenta atrás ni alarma. */
  cerrada?: boolean;
  grande?: boolean;
}) {
  const plazo = plazoVisual(fecha);
  if (!plazo || !fecha) return <Loseta arriba={"\u2014"} abajo="plazo" frase="Sin fecha límite" grande={grande} />;
  const { dia, mes } = diaYMes(fecha);
  const hora = plazo.hora ? ` a las ${plazo.hora}` : "";
  if (plazo.banda === "pasado") {
    const frase = plazo.dias === 0 ? `Venció hoy${hora}` : plazoEnFrase(plazo.dias);
    return <Loseta arriba={dia} abajo={mes} frase={frase} tono={cerrada ? "neutro" : "pasado"} grande={grande} />;
  }
  if (cerrada) return <Loseta arriba={dia} abajo={mes} frase={formatDate(fecha)} grande={grande} />;
  if (plazo.dias === 0)
    return <Loseta arriba="Hoy" abajo={plazo.hora} frase={`Cierra hoy${hora}`} tono="hoy" grande={grande} />;
  return (
    <Loseta
      arriba={dia}
      abajo={mes}
      frase={`${plazoEnFrase(plazo.dias)}${hora}`}
      tono={plazo.banda === "critico" || plazo.banda === "alto" ? "cerca" : "neutro"}
      grande={grande}
    />
  );
}

/** La fecha que manda en cada punto: el plazo, los días que lleva entregada o cuándo se cerró. */
export function LosetaPlazo({ pursuit }: { pursuit: Pursuit }) {
  if (esTerminal(pursuit.status)) {
    if (!pursuit.closed_at) return <Loseta arriba={"\u2014"} frase="Sin fecha de cierre" />;
    const { dia, mes } = diaYMes(pursuit.closed_at);
    return <Loseta arriba={dia} abajo={mes} frase={`Cerrada el ${formatDate(pursuit.closed_at)}`} />;
  }
  if (pursuit.status === "submitted") {
    const dias = pursuit.submitted_at ? -(daysLeft(pursuit.submitted_at) ?? 0) : null;
    if (dias == null) return <Loseta arriba={"\u2014"} frase="Entregada" />;
    if (dias <= 0) return <Loseta arriba="Hoy" frase="Entregada hoy" />;
    return (
      <Loseta
        arriba={String(dias)}
        abajo={dias === 1 ? "día" : "días"}
        frase={`Entregada hace ${dias} ${dias === 1 ? "día" : "días"}`}
      />
    );
  }

  return <LosetaFecha fecha={pursuit.tender_deadline} />;
}

export function AvatarResponsable({ nombre }: { nombre: string | null | undefined }) {
  return (
    <Pista contenido={nombre ?? "Sin responsable"}>
      <span
        role="img"
        aria-label={nombre ?? "Sin responsable"}
        className={cn(
          "text-tf-micro grid size-7 flex-none place-items-center rounded-full font-semibold",
          nombre ? "bg-accent text-accent-foreground" : "border-border text-muted-foreground border border-dashed",
        )}
      >
        {iniciales(nombre)}
      </span>
    </Pista>
  );
}

/** La próxima acción, solo cuando ya pasó su fecha: es lo único que la tarjeta tiene que reclamar. */
export function AccionVencida({ pursuit }: { pursuit: Pursuit }) {
  const dias = plazoVisual(pursuit.next_action_due)?.dias;
  if (!pursuit.next_action || dias == null || dias >= 0 || esTerminal(pursuit.status)) return null;
  return (
    <p className="text-tf-meta text-destructive flex items-start gap-1.5 font-medium">
      <CircleAlert className="mt-0.5 size-3.5 flex-none" aria-hidden="true" />
      <span className="min-w-0 wrap-anywhere">
        {pursuit.next_action}, {cuandoToca(dias)}
      </span>
    </p>
  );
}

/** Cómo acabó y por qué. Una ganada no lleva motivo, así que no se le reclama. */
export function ResultadoCierre({ pursuit }: { pursuit: Pursuit }) {
  if (!esTerminal(pursuit.status)) return null;
  return (
    <p className="text-tf-meta text-muted-foreground flex flex-wrap items-center gap-1.5">
      <PursuitStatusBadge status={pursuit.status} />
      {pursuit.status === "won"
        ? null
        : pursuit.outcome_reason_code
          ? etiquetaMotivo(pursuit.outcome_reason_code)
          : "Sin motivo"}
    </p>
  );
}

/** Lo que se ofertó o, si aún no hay oferta, lo que se licita. */
export function ImporteOportunidad({ pursuit, className }: { pursuit: Pursuit; className?: string }) {
  const importe = esTerminal(pursuit.status)
    ? (pursuit.awarded_amount_eur ?? pursuit.offer_price_eur ?? pursuit.tender_importe)
    : (pursuit.offer_price_eur ?? pursuit.tender_importe);
  if (importe == null) return <span className={cn("text-tf-meta text-muted-foreground", className)}>Sin importe</span>;
  const queEs =
    esTerminal(pursuit.status) && pursuit.awarded_amount_eur != null
      ? "adjudicado"
      : pursuit.offer_price_eur != null
        ? "de oferta"
        : "de licitación";
  return (
    <Pista contenido={`${formatCurrency(importe)} ${queEs}`}>
      <span className={cn("tf-tnum font-display text-tf-lede whitespace-nowrap", className)}>
        {formatCompactCurrency(importe)} <span className="sr-only">{queEs}</span>
      </span>
    </Pista>
  );
}
