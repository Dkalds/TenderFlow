"use client";

import * as React from "react";
import { ExternalLink, Loader2 } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { toast } from "@/lib/toast";
import { CondicionesOficialesBloque } from "@/components/pliego/condiciones-oficiales";
import { EnlaceAlPliego } from "@/components/pliego/enlace-al-pliego";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { Aviso, Panel, PanelEmpty, PanelError, PanelTitle, SectionTitle } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
// Del módulo de los pulgares, no de `chat-thread`: importarlos de allí metía
// el hilo de chat entero (react-markdown incluido) en la pestaña Pliego.
import { FeedbackButtons } from "@/components/feedback-buttons";
import { useCondicionesOficiales, type CondicionesAmbito } from "@/hooks/use-condiciones-oficiales";
import {
  type AnyFact,
  type EvidenceRef,
  type FactSheetStatus,
  type TenderFactSheet,
  useFactSheetDocumentos,
  useTenderFactSheet,
  useTenderFactSheetExtraction,
} from "@/hooks/use-tender-fact-sheet";
import type { DocumentoSummary } from "@/lib/api-types";
import { formatCurrency, formatDate } from "@/lib/utils";
import { urlHttp } from "@/lib/url-http";

const categories: Array<{
  key: keyof TenderFactSheet;
  label: string;
  /** Si el anuncio ya lo trae: entonces no falta aunque el pliego no lo diga. */
  enAnuncio?: (ambito: CondicionesAmbito) => boolean;
}> = [
  { key: "lots", label: "Lotes" },
  {
    key: "award_criteria",
    label: "Criterios de adjudicación",
    enAnuncio: (a) => (a.criterios ?? []).length > 0,
  },
  {
    key: "technical_solvency",
    label: "Solvencia técnica",
    // La clasificación empresarial acredita la técnica y la económica.
    enAnuncio: (a) => (a.solvencia ?? []).some((s) => s.clase !== "economica"),
  },
  {
    key: "economic_solvency",
    label: "Solvencia económica",
    enAnuncio: (a) => (a.solvencia ?? []).some((s) => s.clase !== "tecnica"),
  },
  { key: "guarantees", label: "Garantías", enAnuncio: (a) => (a.garantias ?? []).length > 0 },
  { key: "penalties", label: "Penalizaciones" },
  { key: "service_levels", label: "Niveles de servicio (ANS/SLA)" },
  { key: "subcontracting", label: "Subcontratación" },
  { key: "subrogation", label: "Subrogación de personal (art. 130)" },
  { key: "team_requirements", label: "Equipo requerido" },
  { key: "certifications", label: "Certificaciones" },
  { key: "extensions", label: "Prórrogas" },
  { key: "critical_deadlines", label: "Fechas críticas" },
];

const SCOPE_LABELS: Record<string, string> = { company: "Empresa", team: "Equipo" };

function statusPresentation(status: FactSheetStatus, hechos: number) {
  // `needs_review` ya no llega de la API (ADR-046); sigue en su contrato.
  if (status === "extracted" || status === "needs_review")
    // Sin ningún hecho no hay nada verificado: lo cuenta el apartado de lo no localizado.
    return hechos > 0 ? { label: "Verificada", variant: "success" as const } : null;
  if (status === "failed") return { label: "No disponible", variant: "destructive" as const };
  return { label: "Pendiente", variant: "neutral" as const };
}

/**
 * La confianza que autoinforma el LLM no está calibrada: un "86%" pintado como
 * porcentaje exacto aparenta una precisión que no tiene. Se presenta como
 * ordinal (alta/media/baja) con el número crudo como detalle secundario.
 */
function confidencePresentation(confidence: number): { label: string; pct: number } {
  const pct = Math.round(Math.max(0, Math.min(1, confidence)) * 100);
  if (pct >= 75) return { label: "Confianza alta", pct };
  if (pct >= 45) return { label: "Confianza media", pct };
  return { label: "Confianza baja", pct };
}

/**
 * Lee un campo que solo existe en algunas familias de hechos.
 *
 * La API tipa cada familia por separado (`WeightedCriterion` tiene
 * `weight_pct`, `MonetaryFact` tiene `amount_eur`…). Esta fila las renderiza
 * todas, así que consulta los campos opcionales con una comprobación explícita
 * en vez de asumir un tipo aplanado que la API nunca prometió.
 */
function optionalField<T>(item: AnyFact, key: string): T | null {
  return key in item ? ((item as unknown as Record<string, T | null>)[key] ?? null) : null;
}

/** Etiqueta y enlace de una cita, resueltos contra los metadatos del documento.
 *
 *  Sin el índice (aún cargando, o fila purgada) se degrada al id interno, que
 *  al menos es estable. El enlace añade `#page=N`: los visores de PDF del
 *  navegador lo respetan y abren el documento por la página citada. */
function citaPresentation(
  documentoId: number,
  pageNumber: number,
  docsById: Map<number, DocumentoSummary>,
): { label: string; href: string | null } {
  const doc = docsById.get(documentoId);
  if (!doc) return { label: `Documento ${documentoId} · página ${pageNumber}`, href: null };
  const nombre = doc.filename ?? doc.tipo;
  return {
    label: `${nombre} · página ${pageNumber}`,
    href: urlHttp(doc.uri) ? `${doc.uri}#page=${pageNumber}` : null,
  };
}

function FactRow({
  item,
  docsById,
  onVerPagina,
}: {
  item: AnyFact;
  docsById: Map<number, DocumentoSummary>;
  onVerPagina: (cita: EvidenceRef) => void;
}) {
  const confidence = confidencePresentation(item.confidence);
  const name = optionalField<string>(item, "name");
  const role = optionalField<string>(item, "role");
  const weightPct = optionalField<number>(item, "weight_pct");
  const minThresholdPts = optionalField<number>(item, "minimum_threshold_points");
  const minThresholdPct = optionalField<number>(item, "minimum_threshold_pct");
  const amountEur = optionalField<number>(item, "amount_eur");
  const quantity = optionalField<number>(item, "quantity");
  const minimumYears = optionalField<number>(item, "minimum_years");
  const dateValue = optionalField<string>(item, "date_value");
  const lotNumber = optionalField<string>(item, "lot_number");
  const target = optionalField<string>(item, "target");
  const scope = optionalField<string>(item, "scope");
  const obligatoria = optionalField<boolean>(item, "obligatoria");
  const numPersonas = optionalField<number>(item, "num_personas");
  const costeAnualEur = optionalField<number>(item, "coste_anual_eur");
  const convenio = optionalField<string>(item, "convenio");
  const evidence = item.evidence ?? [];

  const title = name || role || (lotNumber ? `Lote ${lotNumber}` : null) || item.description || "Campo extraído";
  const metadata = [
    lotNumber && title !== `Lote ${lotNumber}` ? `Lote ${lotNumber}` : null,
    weightPct != null ? `Peso ${weightPct}%` : null,
    minThresholdPts != null
      ? `Corte mín. ${minThresholdPts} pts`
      : minThresholdPct != null
        ? `Corte mín. ${minThresholdPct}%`
        : null,
    obligatoria === true ? "Subrogación obligatoria" : obligatoria === false ? "Sin subrogación" : null,
    numPersonas != null ? `${numPersonas} personas a subrogar` : null,
    costeAnualEur != null ? `Coste anual ${formatCurrency(costeAnualEur)}` : null,
    convenio ? `Convenio: ${convenio}` : null,
    amountEur != null ? formatCurrency(amountEur) : null,
    target ? `Objetivo ${target}` : null,
    scope ? (SCOPE_LABELS[scope] ?? null) : null,
    quantity != null ? `${quantity} persona(s)` : null,
    minimumYears != null ? `${minimumYears} años mínimos` : null,
    dateValue ? formatDate(dateValue) : null,
  ].filter(Boolean);
  return (
    <li className="border-divider bg-background rounded-md border p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-tf-body min-w-0 leading-snug font-medium">{title}</p>
        <span className="tf-tnum text-tf-meta text-muted-foreground shrink-0 font-medium">
          {confidence.label} · {confidence.pct}%
        </span>
      </div>
      {item.description && item.description !== title && (
        <p className="text-tf-body text-muted-foreground mt-1">{item.description}</p>
      )}
      {metadata.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {metadata.map((value) => (
            <Badge key={value} size="sm">
              {value}
            </Badge>
          ))}
        </div>
      )}
      <div
        className="bg-muted mt-2 h-1.5 overflow-hidden rounded-full"
        aria-label={`${confidence.label} (${confidence.pct}%)`}
      >
        <div className="bg-primary h-full rounded-full" style={{ width: `${confidence.pct}%` }} />
      </div>
      {evidence.length > 0 && (
        <details className="text-tf-meta mt-3">
          <summary className="text-primary cursor-pointer font-medium hover:underline">
            {evidence.length} cita{evidence.length === 1 ? "" : "s"} verificable
            {evidence.length === 1 ? "" : "s"}
          </summary>
          <ul className="border-divider mt-2 space-y-2 border-l pl-3">
            {evidence.map((cita, index) => {
              const fuente = citaPresentation(cita.documento_id, cita.page_number, docsById);
              return (
                <li key={`${cita.documento_id}-${cita.page_number}-${index}`}>
                  {fuente.href ? (
                    <a
                      href={fuente.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-primary inline-flex items-center gap-1 font-medium hover:underline"
                    >
                      {fuente.label}
                      <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
                      <AvisoPestanaNueva />
                    </a>
                  ) : (
                    <p className="text-muted-foreground font-medium">{fuente.label}</p>
                  )}
                  <blockquote className="text-foreground/85 mt-1 leading-relaxed">«{cita.quote}»</blockquote>
                  {/* F2.5 — la página del pliego con la cita resaltada, sin
                      salir de la ficha: el enlace de arriba lleva al portal,
                      que no siempre responde y nunca marca el fragmento. */}
                  <button
                    type="button"
                    onClick={() => onVerPagina(cita)}
                    className="text-primary mt-1 inline-flex items-center gap-1 font-medium hover:underline"
                  >
                    Ver la cita en su página
                  </button>
                </li>
              );
            })}
          </ul>
        </details>
      )}
    </li>
  );
}

/**
 * La ficha del pliego, con la publicación oficial delante (v148).
 *
 * Criterios, garantías y solvencia los publica PLACSP en el propio anuncio:
 * cuando la API los trae, van primero y con su procedencia, y lo extraído del
 * pliego por el LLM queda debajo, rotulado como tal y con sus citas. Las dos
 * fuentes no se mezclan en una misma lista: cada una dice de dónde sale.
 *
 * `conCondiciones={false}` la deja solo con lo extraído del pliego: /detalle
 * enseña la publicación oficial en su propia sección, Requisitos
 * (`ficha/ficha-requisitos.tsx`), y repetirla aquí sería decirla dos veces.
 */
export function TenderFactSheetPanel({
  licitacionId,
  conCondiciones = true,
}: {
  licitacionId: string;
  conCondiciones?: boolean;
}) {
  // También con `conCondiciones={false}`: Requisitos ya las pidió, y dicen qué
  // apartados no hay que dar por no localizados.
  const oficiales = useCondicionesOficiales(licitacionId);
  const datosOficiales = oficiales.data;
  const hayOficiales = conCondiciones && (datosOficiales?.ambitos?.length ?? 0) > 0;
  const factSheet = useTenderFactSheet(licitacionId);
  const sinLocalizar = categories.filter(
    ({ key, enAnuncio }) =>
      // Sin lotes en el pliego es que hay un solo contrato, no que falten.
      key !== "lots" &&
      !factSheet.data?.facts?.[key]?.length &&
      !(datosOficiales?.ambitos ?? []).some((ambito) => enAnuncio?.(ambito)),
  );
  const extraction = useTenderFactSheetExtraction(licitacionId);
  const documentos = useFactSheetDocumentos(licitacionId);
  const record = factSheet.data;
  const presentation = record ? statusPresentation(record.status, record.field_count) : null;
  const isMissing =
    factSheet.error instanceof Error &&
    "status" in factSheet.error &&
    (factSheet.error as { status?: number }).status === 404;
  const docsById = new Map<number, DocumentoSummary>((documentos.data?.items ?? []).map((doc) => [doc.id, doc]));
  const extracting = extraction.isStarting || extraction.running;
  const [citaAbierta, setCitaAbierta] = React.useState<EvidenceRef | null>(null);
  const docCita = citaAbierta ? docsById.get(citaAbierta.documento_id) : undefined;

  const requestExtraction = async () => {
    try {
      await extraction.start();
      toast.info("Extracción lanzada: la ficha aparecerá aquí en unos minutos");
    } catch {
      // El aviso lo da el global de mutaciones, con el meta.errorTitle del hook (D6).
    }
  };

  const extractButton = (label: string) => (
    <Button variant="outline" size="sm" onClick={() => void requestExtraction()} disabled={extracting}>
      {extracting ? (
        <>
          <Loader2 className="animate-spin" aria-hidden="true" />
          {extraction.etapaDetalle ?? "Extrayendo…"}
        </>
      ) : (
        label
      )}
    </Button>
  );

  return (
    <Panel>
      <PanelTitle
        title="Ficha estructurada del pliego"
        hint={
          hayOficiales
            ? "Primero lo que publica el anuncio oficial; después lo extraído del pliego, con la página que lo cita."
            : "Requisitos que se pueden comprobar en una página concreta del documento."
        }
        actions={presentation ? <Badge variant={presentation.variant}>{presentation.label}</Badge> : undefined}
      />
      {hayOficiales && datosOficiales && (
        <div className="border-divider mb-5 border-b pb-5">
          <CondicionesOficialesBloque datos={datosOficiales} licitacionId={licitacionId} />
        </div>
      )}
      {conCondiciones && oficiales.error != null && (
        <Aviso tone="warning" role="status" className="mb-4">
          No se pudo leer la publicación oficial: lo que sigue es solo lo extraído del pliego.
        </Aviso>
      )}
      {hayOficiales && (
        <SectionTitle className="mb-3" hint="Complementa la publicación oficial">
          Extraído del pliego
        </SectionTitle>
      )}
      <div>
        {factSheet.isLoading ? (
          <div className="space-y-3">
            <Skeleton className="h-5 w-1/3" />
            <Skeleton className="h-24 w-full" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : factSheet.error && !isMissing ? (
          <PanelError
            variant="inline"
            title="No se pudo recuperar la ficha del pliego"
            error={factSheet.error}
            onRetry={() => void factSheet.refetch()}
          />
        ) : !record || record.status === "pending" || record.status === "failed" || !record.facts ? (
          <div>
            <PanelEmpty
              title={extracting ? "Extrayendo la ficha del pliego…" : "Aún no hay una ficha verificable"}
              hint={
                extracting
                  ? "Se están descargando los pliegos pendientes y extrayendo los requisitos. Puedes seguir navegando: la ficha aparecerá aquí sola."
                  : "La ficha se extrae sola al abrir una oportunidad y en las pasadas nocturnas, que priorizan los expedientes con oportunidad o favorito. Puedes lanzarla ahora. Solo se muestra lo que pueda citarse desde el pliego: los campos sin evidencia quedan vacíos."
              }
              action={extractButton(record ? "Reprocesar ficha" : "Extraer ficha")}
            />
            {!extracting && record?.error_detail && (
              // El motivo del último fallo es técnico: plegado, para soporte.
              <details className="text-tf-meta text-muted-foreground mx-auto max-w-[420px] text-center">
                <summary className="text-destructive cursor-pointer">El último intento falló</summary>
                <p className="text-tf-micro mt-1 font-mono break-all">{record.error_detail}</p>
              </details>
            )}
          </div>
        ) : (
          <div className="space-y-5">
            {/* Un anuncio TED que reenvía un expediente de PLACSP no trae pliegos:
                la API devuelve la ficha del expediente original, y se dice. */}
            {record.licitacion_id !== licitacionId && (
              <Aviso tone="info" role="note">
                Pliegos del expediente original {record.licitacion_id}: esta licitación es su republicación y no publica
                documentos propios.
              </Aviso>
            )}
            <div className="tf-tnum text-tf-meta text-muted-foreground flex flex-wrap gap-x-5 gap-y-1">
              <span>{record.field_count} campos con evidencia</span>
              <span>{record.evidence_count} citas verificables</span>
              <span>Versión {record.extraction_version}</span>
            </div>
            {categories.map((category) => {
              const items = record.facts?.[category.key] ?? [];
              return items.length ? (
                <section key={category.key}>
                  <SectionTitle className="mb-2" hint={items.length}>
                    {category.label}
                  </SectionTitle>
                  <ul className="space-y-2">
                    {items.map((item, index) => (
                      <FactRow
                        key={`${category.key}-${index}`}
                        item={item}
                        docsById={docsById}
                        onVerPagina={setCitaAbierta}
                      />
                    ))}
                  </ul>
                </section>
              ) : null;
            })}
            {sinLocalizar.length > 0 && (
              <section>
                <SectionTitle className="mb-2">No localizado con certeza en el pliego</SectionTitle>
                <p className="text-tf-body text-muted-foreground text-pretty">
                  {sinLocalizar.map((category) => category.label).join(" · ")}.{" "}
                  <EnlaceAlPliego licitacionId={licitacionId} />
                </p>
              </section>
            )}
            <div className="border-divider flex items-center justify-between border-t pt-4">
              {/* El de la ficha servida: en una republicación, el expediente original. */}
              <FeedbackButtons modo="ficha" licitacionId={record.licitacion_id} />
              <Button variant="outline" size="sm" onClick={() => void requestExtraction()} disabled={extracting}>
                {extracting && <Loader2 className="animate-spin" aria-hidden="true" />}
                {extracting ? "Extrayendo…" : "Reprocesar"}
              </Button>
            </div>
          </div>
        )}
      </div>
      {/* Montado sólo con una cita abierta: cerrado no pide nada. */}
      {citaAbierta && (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={citaAbierta}
          nombreDocumento={docCita ? (docCita.filename ?? docCita.tipo) : null}
          onClose={() => setCitaAbierta(null)}
        />
      )}
    </Panel>
  );
}
