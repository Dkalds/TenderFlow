"use client";

import * as React from "react";
import { BarraPct } from "@/components/console/dibujos";
import { ROTULO_DATO } from "@/components/console/panel";
import { TextoRecortable } from "@/components/ficha/texto-recortable";
import { contrasteDe, porPeso } from "@/components/ficha/requisitos-datos";
import { porcentaje, type Criterio, type Requisito } from "@/components/ficha/requisitos-tipos";
import { faltaDatoPropio, motivoDeItem, veredictoDeItem } from "@/components/pursuits/checklist-familia";
import { Badge } from "@/components/ui/badge";
import type { ChecklistFamiliaResultado } from "@/hooks/use-pursuit-checklist";
import type { DocumentoSummary, EvidenceRef } from "@/lib/api-types";
import { SERIE_PRINCIPAL, SERIE_RESTO } from "@/lib/chart-colors";
import { cn } from "@/lib/utils";

/**
 * Las filas de Requisitos: la misma para un requisito del anuncio y para uno
 * del pliego. Van separadas por un filete y no en tarjetas: con sesenta datos,
 * sesenta cajas no dejaban ver la lista.
 */

export interface ContextoDeFila {
  /** Metadatos de los documentos, para nombrar cada cita. */
  documentos: ReadonlyMap<number, DocumentoSummary>;
  /** Abre la página del pliego con la cita resaltada. */
  verCita: (cita: EvidenceRef) => void;
  /** Los veredictos de tu organización; vacío donde no se contrasta. */
  familias: readonly ChecklistFamiliaResultado[];
}

/** Los primeros `n` y un botón para el resto. Ocultar uno solo no ahorra nada: el botón ocupa lo mismo. */
export function ListaRecortada<T>({
  items,
  n,
  className,
  children,
}: {
  items: readonly T[];
  n: number;
  className?: string;
  children: (item: T, indice: number) => React.ReactNode;
}) {
  const [entera, setEntera] = React.useState(false);
  const recortable = items.length > n + 1;
  const visibles = recortable && !entera ? items.slice(0, n) : items;
  return (
    <>
      <ul className={className}>{visibles.map(children)}</ul>
      {recortable && (
        <button
          type="button"
          aria-expanded={entera}
          onClick={() => setEntera((valor) => !valor)}
          className="text-tf-meta text-primary hover:text-foreground mt-1 rounded-sm font-medium transition-colors"
        >
          {entera ? "Ver menos" : `Ver ${items.length - n} más`}
        </button>
      )}
    </>
  );
}

/** «PCAP.pdf · p. 14», «p. 68»: el nombre una vez por documento, y cada página abre su cita. */
function Citas({ citas, documentos, verCita }: { citas: EvidenceRef[] } & Omit<ContextoDeFila, "familias">) {
  return citas.map((cita, i) => {
    const doc = documentos.get(cita.documento_id);
    const nombre = doc ? (doc.filename ?? doc.tipo) : `Documento ${cita.documento_id}`;
    const repetido = citas[i - 1]?.documento_id === cita.documento_id;
    return (
      <button
        key={`${cita.documento_id}-${cita.page_number}-${i}`}
        type="button"
        onClick={() => verCita(cita)}
        aria-label={`Ver la cita en ${nombre}, página ${cita.page_number}`}
        className="text-primary inline-flex max-w-full items-baseline font-medium hover:underline"
      >
        {!repetido && (
          <>
            <span className="max-w-56 truncate">{nombre}</span>
            <span className="whitespace-pre"> · </span>
          </>
        )}
        <span className="tf-tnum flex-none">p. {cita.page_number}</span>
      </button>
    );
  });
}

/** Lo medible, dónde lo dice el pliego y, si la lectura no es firme, cuánto fiarse. */
function PieDeFila({ requisito: r, ...cita }: { requisito: Requisito } & Omit<ContextoDeFila, "familias">) {
  if (r.datos.length === 0 && r.citas.length === 0 && !r.confianza) return null;
  return (
    <div className="text-tf-meta mt-0.5 flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
      {r.datos.length > 0 && <span className="tf-tnum font-medium">{r.datos.join(" · ")}</span>}
      <Citas citas={r.citas} {...cita} />
      {r.confianza && (
        <Badge size="sm" variant="warning">
          Confianza {r.confianza}
        </Badge>
      )}
    </div>
  );
}

const VEREDICTO = {
  cumple: { rotulo: "Lo cumples", variant: "success" },
  no_cumple: { rotulo: "No lo cumples", variant: "destructive" },
  desconocido: { rotulo: "Sin contrastar", variant: "neutral" },
} as const;

/** Un requisito. Si le falta tu dato no lleva veredicto: lo dice una vez «¿Cumples lo que piden?». */
export function FilaRequisito({ requisito: r, familias, ...cita }: { requisito: Requisito } & ContextoDeFila) {
  const item = contrasteDe(r, familias);
  const veredicto = item && !faltaDatoPropio(item) ? VEREDICTO[veredictoDeItem(item)] : null;
  return (
    <li className="py-2.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <TextoRecortable texto={r.titulo} className="text-tf-body" />
        </div>
        {veredicto && (
          <Badge size="sm" variant={veredicto.variant} className="flex-none">
            {veredicto.rotulo}
          </Badge>
        )}
      </div>
      {r.detalle && <TextoRecortable texto={r.detalle} className="text-tf-meta text-muted-foreground" />}
      <PieDeFila requisito={r} {...cita} />
      {veredicto && item && <p className="text-tf-meta text-muted-foreground mt-0.5">{motivoDeItem(item)}</p>}
    </li>
  );
}

/** Criterios a la vista sin pedir el resto: con seis se ve dónde está el peso. */
const CRITERIOS_VISIBLES = 6;

/**
 * Los criterios de mayor a menor peso, cada uno con su barra. Las barras se
 * miden contra la mayor, para que un 3 % y un 5 % se distingan; la cifra es la
 * publicada. El precio va en verde: es lo primero que se busca.
 */
export function ListaCriterios({ criterios, ...cita }: { criterios: Criterio[] } & Omit<ContextoDeFila, "familias">) {
  const ordenados = porPeso(criterios);
  const mayor = Math.max(...criterios.map((c) => c.pct ?? 0)) || 1;
  return (
    <ListaRecortada items={ordenados} n={CRITERIOS_VISIBLES} className="flex flex-col">
      {(criterio, i) => (
        <li key={`${criterio.titulo}-${i}`} className="py-1.5">
          <div
            className={cn(criterio.pct != null && "grid grid-cols-[minmax(0,1fr)_28%_2.75rem] items-center gap-x-3")}
          >
            <p className={cn("text-tf-body", criterio.esPrecio && "font-semibold")}>
              {criterio.titulo}
              {criterio.esPrecio && !/precio|econ[oó]mic/i.test(criterio.titulo) && (
                <span className="text-muted-foreground font-normal"> · Precio</span>
              )}
            </p>
            {criterio.pct != null && (
              <>
                <BarraPct
                  pct={(criterio.pct / mayor) * 100}
                  color={criterio.esPrecio ? SERIE_PRINCIPAL : SERIE_RESTO}
                  className="h-2.5 rounded-sm"
                />
                <span className="tf-tnum text-tf-body text-right font-semibold">{porcentaje(criterio.pct)}</span>
              </>
            )}
          </div>
          {criterio.detalle && (
            <TextoRecortable texto={criterio.detalle} className="text-tf-meta text-muted-foreground" />
          )}
          {criterio.hijos.length > 0 && (
            <ul className="text-tf-meta text-muted-foreground mt-1 space-y-0.5 pl-3">
              {criterio.hijos.map((hijo) => (
                <li key={hijo.texto} className="flex items-baseline justify-between gap-3">
                  <span>{hijo.texto}</span>
                  {hijo.peso && <span className="tf-tnum flex-none">{hijo.peso}</span>}
                </li>
              ))}
            </ul>
          )}
          <PieDeFila requisito={criterio} {...cita} />
        </li>
      )}
    </ListaRecortada>
  );
}

/** Un subgrupo de un apartado: un lote, o una de las dos fuentes. */
export function RotuloDeLista({ children }: { children: React.ReactNode }) {
  return <p className={cn(ROTULO_DATO, "mt-2")}>{children}</p>;
}
