"use client";

/**
 * Un contrato que responde a la pregunta, en una fila.
 *
 * Enseña lo que se pudo pedir —quién compra y quién ganó, presupuesto,
 * adjudicado, baja, tarifa y fechas—, para comprobar de un vistazo que cumple.
 * La baja va frente al límite que se pidió: se ve cuánto sobra o falta.
 */

import dynamic from "next/dynamic";
import { useState } from "react";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import type { EvidenceRef } from "@/lib/api-types";
import { cn, formatCurrency, formatFechaExpediente } from "@/lib/utils";
import { BAJA_TOPE } from "../_lib/bajas";
import { DUDA } from "../_lib/avisos";
import { eurosHora, type Contrato } from "../_lib/ficha";
import { tantoPorCiento } from "../_lib/frases";
import { plazoDe } from "../_lib/plazo";
import { AccionesExpediente } from "./acciones-expediente";

const PaginaPliegoDialog = dynamic(() =>
  import("@/components/pliego/pagina-pliego-dialog").then((modulo) => modulo.PaginaPliegoDialog),
);

/** En qué lista está: es el color de su punto, el mismo que en el dibujo. */
export type Grupo = "cumple" | "duda" | "cercano";
const PUNTO: Record<Grupo, string> = {
  cumple: "fill-primary",
  duda: "fill-sol stroke-muted-foreground",
  cercano: "fill-border stroke-muted-foreground",
};

const CIFRA = "font-display text-tf-title tf-tnum";

function Tarifa({ id, tarifa }: { id: string; tarifa: NonNullable<Contrato["tarifa"]> }) {
  const [cita, setCita] = useState<EvidenceRef | null>(null);
  const { documento_id, pagina } = tarifa;
  return (
    <div>
      <p className={CIFRA}>{eurosHora(tarifa.eur_hora)}</p>
      <p>{tarifa.perfil}</p>
      {documento_id != null && pagina != null && (
        <Button
          type="button"
          variant="link"
          size="sm"
          className="px-0"
          onClick={() => setCita({ documento_id, page_number: pagina, quote: "", ocr: false })}
        >
          Ver en el pliego, p. {pagina}
        </Button>
      )}
      {cita && <PaginaPliegoDialog licitacionId={id} cita={cita} onClose={() => setCita(null)} />}
    </div>
  );
}

/** La baja en el mismo eje del dibujo, con la marca del límite. */
function Regla({ baja, limite, grupo }: { baja: number; limite: number | null; grupo: Grupo }) {
  const x = (b: number) => 6 + Math.min(Math.max(b, 0), BAJA_TOPE) * 1.54;
  const corte = limite == null ? 116 : x(limite);
  return (
    <svg width="120" height="16" viewBox="0 0 120 16" aria-hidden="true" className="stroke-muted-foreground flex-none">
      <path d={`M4 8H${corte}`} strokeWidth="2" />
      {limite != null && (
        <>
          <path d={`M${corte} 8H116`} strokeWidth="1.5" strokeDasharray="2 4" />
          <path d={`M${corte} 1V15`} strokeWidth="2" />
        </>
      )}
      <circle cx={x(baja)} cy="8" r="5" className={PUNTO[grupo]} />
    </svg>
  );
}

function Baja({
  contrato: c,
  baja,
  limite,
  grupo,
}: { contrato: Contrato; baja: number } & Pick<Props, "limite" | "grupo">) {
  // La baja puede ser la de un lote: entonces sus importes no son los del contrato.
  const deUnLote =
    c.baja_base != null &&
    c.baja_adjudicado != null &&
    (c.baja_base !== c.presupuesto || c.baja_adjudicado !== c.adjudicado);
  return (
    <div>
      <p className="flex items-center gap-3">
        <span className={cn(CIFRA, "min-w-16")}>
          <span className="sr-only">Baja del </span>
          {tantoPorCiento(baja)}
        </span>
        <Regla baja={baja} limite={limite} grupo={grupo} />
      </p>
      {deUnLote && (
        <p>
          {formatCurrency(c.baja_base)} → {formatCurrency(c.baja_adjudicado)}
        </p>
      )}
    </div>
  );
}

function Importe({ presupuesto, adjudicado }: Contrato) {
  const principal = adjudicado ?? presupuesto;
  if (principal == null) return <p>Sin importe publicado</p>;
  return (
    <p className="tf-tnum">
      <span className="text-tf-body text-foreground font-semibold">{formatCurrency(principal)}</span>{" "}
      <span className="@min-[48rem]:block">
        {adjudicado == null
          ? "de presupuesto"
          : presupuesto == null
            ? "adjudicado"
            : `de ${formatCurrency(presupuesto)} de presupuesto`}
      </span>
    </p>
  );
}

interface Props {
  contrato: Contrato;
  nivel: "h3" | "h4";
  grupo: Grupo;
  /** La baja mínima que se pide. */
  limite: number | null;
  /** Sus dudas ya se dicen una vez en la cabecera de la lista. */
  callarDudas?: boolean;
  marcado: boolean;
  sinHueco: boolean;
  onAlternar: (contrato: Contrato) => void;
}

export function ContratoEncontrado({
  contrato: c,
  nivel: Titulo,
  grupo,
  limite,
  callarDudas = false,
  marcado,
  sinHueco,
  onAlternar,
}: Props) {
  const plazo = plazoDe(c.fecha_limite);
  const donde = [
    c.organo,
    c.ccaa,
    c.fecha_adjudicacion
      ? `Adjudicado el ${formatFechaExpediente(c.fecha_adjudicacion)}`
      : c.fecha_publicacion && `Publicado el ${formatFechaExpediente(c.fecha_publicacion)}`,
  ].filter(Boolean);
  const dudas = callarDudas ? [] : (c.dudas ?? []);

  return (
    <li>
      <article
        aria-label={c.titulo ?? c.id_externo}
        className={cn(
          "text-tf-meta text-muted-foreground grid grid-cols-[0.875rem_minmax(0,1fr)] gap-x-4 gap-y-2 px-4 py-3.5",
          "@min-[48rem]:grid-cols-[0.875rem_minmax(0,1fr)_14.5rem_10.5rem] @min-[75rem]:grid-cols-[0.875rem_minmax(0,1fr)_14.5rem_10.5rem_auto]",
          marcado && "bg-accent",
        )}
      >
        <svg viewBox="0 0 14 14" aria-hidden="true" className="mt-1 size-3.5">
          <circle cx="7" cy="7" r="6.5" className={PUNTO[grupo]} />
        </svg>
        <div className="min-w-0">
          <Titulo className="text-tf-lede text-foreground line-clamp-3 text-pretty">
            <EnlaceFicha idExterno={c.id_externo} className="hover:underline">
              {c.titulo ?? "Sin título"}
            </EnlaceFicha>
          </Titulo>
          <p className="mt-0.5 line-clamp-2">{donde.join(" · ")}</p>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
            {c.estado && <StatusBadge value={c.estado} className="flex-none" />}
            {plazo && !plazo.vencido && <span className="text-foreground font-medium">{plazo.texto}</span>}
            {c.adjudicatarias.length > 0 && (
              <span className="min-w-0">
                Ganó <span className="text-foreground">{c.adjudicatarias.slice(0, 3).join(", ")}</span>
                {c.adjudicatarias.length > 3 && ` y ${c.adjudicatarias.length - 3} más`}
              </span>
            )}
          </p>
        </div>
        <div className="col-start-2 space-y-1 empty:hidden @min-[48rem]:col-start-3">
          {c.tarifa && <Tarifa id={c.id_externo} tarifa={c.tarifa} />}
          {c.baja_pct != null && <Baja contrato={c} baja={c.baja_pct} limite={limite} grupo={grupo} />}
          {c.vence && (
            <p>
              Vence el{" "}
              <span className="text-tf-body text-foreground font-semibold">{formatFechaExpediente(c.vence)}</span>
            </p>
          )}
          {dudas.length > 0 && <p>{dudas.map((d) => DUDA[d]).join(". ")}.</p>}
        </div>
        <div className="col-start-2 @min-[48rem]:col-start-4">
          <Importe {...c} />
        </div>
        <div className="col-start-2 flex flex-wrap items-center gap-1.5 @min-[48rem]:col-end-5 @min-[75rem]:col-start-5 @min-[75rem]:col-end-auto @min-[75rem]:self-start">
          <AccionesExpediente
            idExterno={c.id_externo}
            marcado={marcado}
            sinHueco={sinHueco}
            onAlternar={() => onAlternar(c)}
          />
        </div>
      </article>
    </li>
  );
}
