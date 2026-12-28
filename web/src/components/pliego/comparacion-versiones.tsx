"use client";

import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { CambioClausula, ComparacionDocumento, TramoClausula } from "@/hooks/use-cambios-pliego";
import type { EvidenceRef } from "@/lib/api-types";
import { formatDate, formatNumber } from "@/lib/utils";

/**
 * Una versión del pliego frente a la que sustituyó (CU-47): qué cláusulas
 * cambian, agrupadas por familia en el orden en que las manda la API, con el
 * antes, el después y la página de cada uno.
 */

type Familia = CambioClausula["familia"];
type Motivo = NonNullable<ComparacionDocumento["motivo_nueva"]>;

const FAMILIA: Record<Familia, string> = {
  plazo: "Plazos",
  presupuesto: "Presupuesto y precio",
  solvencia: "Solvencia",
  criterios: "Criterios de adjudicación",
  garantias: "Garantías",
  penalidades: "Penalidades",
  otros: "Otros cambios",
};

const TIPO: Record<CambioClausula["tipo"], string> = {
  modificada: "Modificada",
  anadida: "Añadida",
  quitada: "Quitada",
};

const MOTIVO: Record<Motivo, string> = {
  ocr: "está escaneada y su texto sale de un reconocimiento de imagen, que se equivoca en letras y cifras",
  sin_texto: "está escaneada y no tiene texto que leer",
  sin_leer: "todavía no se ha leído",
  no_legible: "no se pudo descargar o leer",
};

const TIPO_DOCUMENTO: Record<string, string> = {
  legal: "Pliego administrativo",
  technical: "Pliego técnico",
};

/** Cambios que se ven de entrada en cada documento; el resto, con un clic. */
const VISIBLES = 8;

export function nombreDe(doc: { filename?: string | null; tipo: string }): string {
  return doc.filename ?? TIPO_DOCUMENTO[doc.tipo] ?? "Documento adicional";
}

function Tramos({ tramos, como: Marca }: { tramos: TramoClausula[]; como: "del" | "ins" }) {
  return (
    <>
      {tramos.map((tramo, i) => (
        <React.Fragment key={i}>
          {i > 0 && " "}
          {tramo.cambia ? (
            <Marca
              className={
                Marca === "del"
                  ? "bg-destructive/10 decoration-destructive/60 rounded-sm px-0.5"
                  : "bg-success/10 rounded-sm px-0.5 font-medium no-underline"
              }
            >
              {tramo.texto}
            </Marca>
          ) : (
            tramo.texto
          )}
        </React.Fragment>
      ))}
    </>
  );
}

function Lado({
  rotulo,
  tramos,
  cita,
  como,
  onVerPagina,
}: {
  rotulo: string;
  tramos: TramoClausula[];
  cita: EvidenceRef | null | undefined;
  como: "del" | "ins";
  onVerPagina: (cita: EvidenceRef) => void;
}) {
  if (tramos.length === 0) return null;
  return (
    <div className="min-w-0">
      <p className="text-tf-meta text-muted-foreground flex items-baseline gap-2">
        {rotulo}
        {cita && (
          <button
            type="button"
            className="text-primary rounded-sm hover:underline"
            aria-label={`${rotulo}: abrir la página ${cita.page_number}`}
            onClick={() => onVerPagina(cita)}
          >
            página {cita.page_number}
          </button>
        )}
      </p>
      <p className="text-tf-body mt-0.5 max-w-[75ch] leading-relaxed break-words">
        <Tramos tramos={tramos} como={como} />
      </p>
    </div>
  );
}

function Cambio({ cambio, onVerPagina }: { cambio: CambioClausula; onVerPagina: (cita: EvidenceRef) => void }) {
  return (
    <li className="space-y-1.5 py-3 first:pt-0 last:pb-0">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge size="sm">{TIPO[cambio.tipo]}</Badge>
        {cambio.apartado && (
          <span className="text-tf-meta text-muted-foreground min-w-0 break-words">{cambio.apartado}</span>
        )}
      </p>
      <Lado rotulo="Antes" tramos={cambio.antes ?? []} cita={cambio.cita_antes} como="del" onVerPagina={onVerPagina} />
      <Lado
        rotulo="Ahora"
        tramos={cambio.despues ?? []}
        cita={cambio.cita_despues}
        como="ins"
        onVerPagina={onVerPagina}
      />
    </li>
  );
}

/** Cambios seguidos de la misma familia: la API ya los manda ordenados. */
function porFamilia(cambios: CambioClausula[]): [Familia, CambioClausula[]][] {
  const grupos: [Familia, CambioClausula[]][] = [];
  for (const cambio of cambios) {
    const ultimo = grupos.at(-1);
    if (ultimo && ultimo[0] === cambio.familia) ultimo[1].push(cambio);
    else grupos.push([cambio.familia, [cambio]]);
  }
  return grupos;
}

function motivoNoComparable(c: ComparacionDocumento): string {
  const partes = [
    c.motivo_anterior ? `la versión anterior ${MOTIVO[c.motivo_anterior]}` : null,
    c.motivo_nueva ? `la nueva ${MOTIVO[c.motivo_nueva]}` : null,
  ].filter(Boolean);
  return `No se pueden comparar: ${partes.join(", y ")}.`;
}

export function ComparacionVersiones({
  comparacion,
  onVerPagina,
}: {
  comparacion: ComparacionDocumento;
  onVerPagina: (cita: EvidenceRef, documento: string) => void;
}) {
  const [todos, setTodos] = React.useState(false);
  const cambios = comparacion.cambios ?? [];
  const total = comparacion.total_cambios ?? 0;
  const visibles = todos ? cambios : cambios.slice(0, VISIBLES);
  const antes = nombreDe(comparacion.anterior);
  const ahora = nombreDe(comparacion.nueva);
  const ver = (cita: EvidenceRef) =>
    onVerPagina(cita, cita.documento_id === comparacion.anterior.id ? `${antes} (versión anterior)` : ahora);
  return (
    <div>
      <p className="text-tf-body font-medium break-words">{ahora}</p>
      <p className="text-tf-meta text-muted-foreground break-words">
        Sustituye a {antes === ahora ? "la versión anterior" : antes} · {formatDate(comparacion.nueva.detectado_at)}
        {comparacion.estado === "con_cambios" &&
          ` · ${formatNumber(total)} ${total === 1 ? "cambio" : "cambios"} en el texto`}
      </p>
      {comparacion.estado === "sin_cambios" && (
        <p className="text-tf-meta text-muted-foreground mt-1">
          {comparacion.comparado_hasta
            ? "Sin cambios en la parte comparada."
            : "El texto es el mismo: se volvió a publicar sin cambios."}
        </p>
      )}
      {comparacion.estado === "no_comparable" && (
        <p className="text-tf-meta text-muted-foreground mt-1 max-w-[75ch]">
          {motivoNoComparable(comparacion)} Ábrelos para revisarlos a mano.
        </p>
      )}
      {porFamilia(visibles).map(([familia, lista]) => (
        <div key={familia} className="mt-3">
          <h4 className="text-tf-meta mb-2 font-semibold">{FAMILIA[familia]}</h4>
          <ul className="divide-divider divide-y">
            {lista.map((cambio, i) => (
              <Cambio key={i} cambio={cambio} onVerPagina={ver} />
            ))}
          </ul>
        </div>
      ))}
      {!todos && cambios.length > VISIBLES && (
        <Button size="sm" variant="outline" className="mt-3" onClick={() => setTodos(true)}>
          Ver {formatNumber(cambios.length - VISIBLES)} más
        </Button>
      )}
      {todos && total > cambios.length && (
        <p className="text-tf-meta text-muted-foreground mt-3">
          Se muestran los {formatNumber(cambios.length)} primeros de {formatNumber(total)}.
        </p>
      )}
      {comparacion.comparado_hasta != null && (
        <p className="text-tf-meta text-muted-foreground mt-3">
          Documento muy largo: comparado solo hasta la página {formatNumber(comparacion.comparado_hasta)}.
        </p>
      )}
    </div>
  );
}
