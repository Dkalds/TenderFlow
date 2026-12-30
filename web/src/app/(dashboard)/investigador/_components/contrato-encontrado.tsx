"use client";

/**
 * Un contrato que responde a la pregunta.
 *
 * Enseña lo que se pudo pedir —quién compra y quién ganó, presupuesto,
 * adjudicado, baja, tarifa y fechas—, para comprobar de un vistazo que cumple.
 */

import dynamic from "next/dynamic";
import { useState } from "react";
import { Panel } from "@/components/console/panel";
import { EnlaceFicha } from "@/components/ficha/enlace-ficha";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import type { EvidenceRef } from "@/lib/api-types";
import { formatCurrency, formatFechaExpediente, formatPercent } from "@/lib/utils";
import { DUDA, eurosHora, type Contrato } from "../_lib/ficha";
import { plazoDe } from "../_lib/plazo";
import { AccionesExpediente } from "./acciones-expediente";

const PaginaPliegoDialog = dynamic(() =>
  import("@/components/pliego/pagina-pliego-dialog").then((modulo) => modulo.PaginaPliegoDialog),
);

function Dato({ rotulo, children }: { rotulo: string; children: React.ReactNode }) {
  return (
    <span>
      <span className="text-muted-foreground">{rotulo}</span> <span className="font-medium">{children}</span>
    </span>
  );
}

function Tarifa({ id, tarifa }: { id: string; tarifa: NonNullable<Contrato["tarifa"]> }) {
  const [cita, setCita] = useState<EvidenceRef | null>(null);
  const { documento_id, pagina } = tarifa;
  return (
    <>
      <Dato rotulo={`${tarifa.perfil}:`}>{eurosHora(tarifa.eur_hora)}</Dato>
      {documento_id != null && pagina != null && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => setCita({ documento_id, page_number: pagina, quote: "", ocr: false })}
        >
          Ver en el pliego, p. {pagina}
        </Button>
      )}
      {cita && <PaginaPliegoDialog licitacionId={id} cita={cita} onClose={() => setCita(null)} />}
    </>
  );
}

interface Props {
  contrato: Contrato;
  nivel: "h3" | "h4";
  /** Sus dudas ya se dicen una vez en el rótulo del grupo. */
  callarDudas?: boolean;
  marcado: boolean;
  sinHueco: boolean;
  onAlternar: (contrato: Contrato) => void;
}

export function ContratoEncontrado({
  contrato: c,
  nivel: Titulo,
  callarDudas = false,
  marcado,
  sinHueco,
  onAlternar,
}: Props) {
  const plazo = plazoDe(c.fecha_limite);
  // La baja puede ser la de un lote: entonces sus importes no son los del contrato.
  const deUnLote =
    c.baja_base != null &&
    c.baja_adjudicado != null &&
    (c.baja_base !== c.presupuesto || c.baja_adjudicado !== c.adjudicado);

  return (
    <Panel role="article" aria-label={c.titulo ?? c.id_externo} tono={marcado ? "accent" : undefined}>
      <div className="flex items-start justify-between gap-3">
        <Titulo className="font-display text-tf-lede line-clamp-3 min-w-0 font-semibold text-pretty">
          <EnlaceFicha idExterno={c.id_externo} className="hover:underline">
            {c.titulo ?? "Sin título"}
          </EnlaceFicha>
        </Titulo>
        {c.estado && <StatusBadge value={c.estado} className="flex-none" />}
      </div>

      <p className="text-tf-meta text-muted-foreground mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5">
        {c.organo && <span className="min-w-0 truncate">{c.organo}</span>}
        {c.ccaa && <span>{c.ccaa}</span>}
        {plazo && !plazo.vencido && <span className="text-foreground font-medium">{plazo.texto}</span>}
        {c.fecha_adjudicacion ? (
          <span>Adjudicado el {formatFechaExpediente(c.fecha_adjudicacion)}</span>
        ) : (
          c.fecha_publicacion && <span>Publicado el {formatFechaExpediente(c.fecha_publicacion)}</span>
        )}
        {c.vence && <span>Vence el {formatFechaExpediente(c.vence)}</span>}
      </p>

      <div className="text-tf-body mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        {c.presupuesto != null && <Dato rotulo="Presupuesto">{formatCurrency(c.presupuesto)}</Dato>}
        {c.adjudicado != null && <Dato rotulo="Adjudicado">{formatCurrency(c.adjudicado)}</Dato>}
        {c.baja_pct != null && (
          <Dato rotulo="Baja">
            {formatPercent(c.baja_pct)}
            {deUnLote && ` (${formatCurrency(c.baja_base)} → ${formatCurrency(c.baja_adjudicado)})`}
          </Dato>
        )}
        {c.tarifa && <Tarifa id={c.id_externo} tarifa={c.tarifa} />}
      </div>

      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        {c.adjudicatarias.length > 0 && (
          <span className="text-tf-meta min-w-0">
            <span className="text-muted-foreground">Ganó</span> {c.adjudicatarias.slice(0, 3).join(", ")}
            {c.adjudicatarias.length > 3 && ` y ${c.adjudicatarias.length - 3} más`}
          </span>
        )}
        {!callarDudas && (c.dudas?.length ?? 0) > 0 && (
          <span className="text-tf-meta text-muted-foreground">{c.dudas?.map((d) => DUDA[d]).join(". ")}.</span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-1">
          <AccionesExpediente
            idExterno={c.id_externo}
            marcado={marcado}
            sinHueco={sinHueco}
            onAlternar={() => onAlternar(c)}
          />
        </div>
      </div>
    </Panel>
  );
}
