"use client";

import * as React from "react";
import { Check, FileText, HelpCircle, X } from "lucide-react";
import { EnlaceIr, SUPERFICIE_PANEL } from "@/components/console/panel";
import {
  COMPLETAR_CAPACIDAD,
  faltaDatoPropio,
  motivoDeItem,
  plataformaDe,
} from "@/components/pursuits/veredicto-requisito";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ChecklistVeredicto, GoNoGoChecklist } from "@/hooks/use-pursuit-checklist";
import type { DocumentoSummary, EvidenceRef } from "@/lib/api-types";
import { llevarA } from "@/lib/llevar-a";
import { cn, formatDate } from "@/lib/utils";
import { loQuePide, loTuyo, VEREDICTO, type FamiliaEncaje, type Requisito } from "../_lib/encaje";

export interface CitasDelPliego {
  documentos: ReadonlyMap<number, DocumentoSummary>;
  verCita: (cita: EvidenceRef) => void;
}

const MARCA: Record<ChecklistVeredicto, { icono: typeof Check; clase: string }> = {
  cumple: { icono: Check, clase: "bg-success/15 text-success" },
  no_cumple: { icono: X, clase: "bg-destructive/10 text-destructive" },
  desconocido: { icono: HelpCircle, clase: "bg-muted text-muted-foreground" },
};

function Marca({ veredicto }: { veredicto: ChecklistVeredicto }) {
  const { icono: Icono, clase } = MARCA[veredicto];
  return (
    <span className={cn("grid size-6.5 flex-none place-items-center rounded-full", clase)}>
      <Icono aria-hidden="true" className="size-4" />
      <span className="sr-only">{VEREDICTO[veredicto]}:</span>
    </span>
  );
}

/** Por qué ese veredicto, dónde lo dice el pliego y qué se puede hacer. */
export function DetalleRequisito({ requisito, documentos, verCita }: { requisito: Requisito } & CitasDelPliego) {
  const { item, veredicto, pide } = requisito;
  const citas = item.evidencia ?? [];
  const oficial = plataformaDe(item.fuente);
  return (
    <div className="text-tf-body space-y-3">
      {pide?.detalle || pide?.confianza ? (
        <p className="text-muted-foreground text-pretty wrap-anywhere">
          {pide.detalle}{" "}
          {pide.confianza ? (
            <Badge size="sm" variant="warning">
              Confianza {pide.confianza}
            </Badge>
          ) : null}
        </p>
      ) : null}
      <p className="text-pretty wrap-anywhere">{motivoDeItem(item)}</p>
      {citas.length > 0 ? (
        <ul className="space-y-3">
          {citas.map((cita, i) => {
            const doc = documentos.get(cita.documento_id);
            return (
              <li key={`${cita.documento_id}-${cita.page_number}-${i}`}>
                <q className="text-muted-foreground block text-pretty wrap-anywhere">{cita.quote}</q>
                <button
                  type="button"
                  onClick={() => verCita(cita)}
                  className="diana-tactil text-tf-meta text-primary mt-1 inline-flex max-w-full items-center gap-1.5 rounded-sm font-medium hover:underline"
                >
                  <FileText aria-hidden="true" className="size-3.5 flex-none" />
                  <span className="truncate">
                    {doc ? (doc.filename ?? doc.tipo) : `Documento ${cita.documento_id}`}
                  </span>
                  <span className="tf-tnum flex-none">
                    <span className="sr-only">, página</span>
                    <span aria-hidden="true">p.</span> {cita.page_number}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-tf-meta text-muted-foreground">
          {oficial
            ? `Sale de la publicación oficial en ${oficial}, que no lleva página.`
            : "Sin cita del pliego para este requisito."}
        </p>
      )}
      {veredicto === "cumple" ? null : faltaDatoPropio(item) || !item.dato_organizacion ? (
        <EnlaceIr href={COMPLETAR_CAPACIDAD}>Completar la capacidad de tu organización</EnlaceIr>
      ) : veredicto === "desconocido" ? (
        <Button type="button" variant="outline" size="sm" onClick={() => llevarA("ficha-preguntas")}>
          Preguntar al órgano
        </Button>
      ) : null}
    </div>
  );
}

/** De qué ficha y de qué publicación sale: sin decirlo, el veredicto no se puede volver a comprobar. */
export function Procedencia({ contraste: c }: { contraste: GoNoGoChecklist }) {
  const partes = [
    c.ficha_actualizada ? `la ficha del ${formatDate(c.ficha_actualizada)}` : null,
    c.condiciones_actualizadas ? `la publicación oficial del ${formatDate(c.condiciones_actualizadas)}` : null,
  ].filter(Boolean);
  const vacias = (c.familias ?? []).filter((familia) => familia.sin_hechos).map((familia) => familia.etiqueta);
  return (
    <>
      {vacias.length > 0 ? <>Sin requisitos leídos en el pliego: {vacias.join(", ").toLowerCase()}. </> : null}
      {partes.length > 0 ? `Contrastado con ${partes.join(" y ")}` : "Sin versión de ficha declarada"}
      {c.extraction_version ? ` (extractor ${c.extraction_version})` : null}. Esto no decide el Go/No-Go: lo propone.
    </>
  );
}

const COLUMNAS = "grid grid-cols-[minmax(0,1fr)_1.625rem_minmax(0,1fr)] items-center gap-x-4 px-4 md:px-5";

/** Lo que piden frente a lo que tienes, por familias. Sin panel lateral, el detalle se abre en su fila. */
export function TablaEncaje({
  id,
  familias,
  contraste,
  elegido,
  elegir,
  lateral,
  children,
}: {
  id: string;
  familias: readonly FamiliaEncaje[];
  contraste: GoNoGoChecklist;
  elegido: string | undefined;
  elegir: (clave: string) => void;
  /** Hay sitio al lado para el requisito elegido. */
  lateral: boolean;
  children: (requisito: Requisito) => React.ReactNode;
}) {
  return (
    <section
      id={id}
      tabIndex={-1}
      aria-label="Lo que piden y lo que tienes"
      className={cn(SUPERFICIE_PANEL, "min-w-0 overflow-clip outline-none")}
    >
      <h2 className={cn(COLUMNAS, "font-display text-tf-title min-h-14 font-semibold")}>
        <span>Lo que piden</span>
        <span className="sr-only"> y </span>
        <span className="col-start-3">Lo que tienes</span>
      </h2>
      {familias.map(({ clave, etiqueta, requisitos }) => {
        const plataforma = plataformaDe(requisitos[0]?.item.fuente);
        return (
          <section key={clave} aria-label={etiqueta}>
            <h3 className="border-divider-subtle bg-background text-tf-meta text-muted-foreground flex min-h-8 flex-wrap items-center gap-x-2 border-t px-4 py-1 font-semibold md:px-5">
              {etiqueta}
              {plataforma ? (
                <Badge variant="info" size="sm">
                  Publicación oficial ({plataforma})
                </Badge>
              ) : null}
            </h3>
            <ul>
              {requisitos.map((requisito) => {
                const esEste = requisito.clave === elegido;
                return (
                  <li key={requisito.clave} className="border-divider-subtle border-t">
                    <button
                      id={`requisito-${requisito.clave}`}
                      type="button"
                      {...(lateral ? { "aria-pressed": esEste } : { "aria-expanded": esEste })}
                      onClick={() => elegir(requisito.clave)}
                      className={cn(
                        COLUMNAS,
                        "hover:bg-accent text-tf-body min-h-12 w-full cursor-pointer py-2.5 text-left transition-colors",
                        esEste && "bg-primary-selected",
                      )}
                    >
                      <span className={cn("wrap-anywhere", !esEste && "line-clamp-2")}>
                        <span className="font-medium">{requisito.item.requisito}</span>
                        <span className="tf-tnum text-tf-meta text-muted-foreground">
                          {" "}
                          {loQuePide(requisito).join(" · ")}
                        </span>
                      </span>
                      <Marca veredicto={requisito.veredicto} />
                      <span
                        className={cn(
                          "wrap-anywhere",
                          !esEste && "line-clamp-2",
                          requisito.veredicto === "no_cumple" && "text-destructive",
                          requisito.veredicto === "desconocido" && "text-muted-foreground",
                        )}
                      >
                        {loTuyo(requisito)}
                      </span>
                    </button>
                    {esEste && !lateral ? (
                      <div className="border-divider-subtle border-t px-4 py-4 md:px-5">{children(requisito)}</div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      <p className="border-divider-subtle text-tf-meta text-muted-foreground border-t px-4 py-3 text-pretty md:px-5">
        <Procedencia contraste={contraste} />
      </p>
    </section>
  );
}
