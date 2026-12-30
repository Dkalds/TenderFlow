"use client";

import * as React from "react";
import { Download, FileDown, Loader2, RefreshCw } from "lucide-react";
import { toast } from "@/lib/toast";
import { PanelEmpty, PanelError, SUPERFICIE_PANEL } from "@/components/console/panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { PaginaPliegoDialog } from "@/components/pliego/pagina-pliego-dialog";
import { CitasOrganizacion } from "@/components/pursuits/citas-organizacion";
import { guionAMarkdown, useGuionOferta, type FicheroGuion } from "@/hooks/use-guion-oferta";
import { useFactSheetDocumentos } from "@/hooks/use-tender-fact-sheet";
import { ApiError } from "@/lib/api-client";
import { descargarBlob } from "@/lib/export";
import { getErrorMessage } from "@/lib/query-feedback";
import { cn } from "@/lib/utils";
import type { EvidenceRef } from "@/lib/api-types";

const FICHEROS: { fichero: FicheroGuion; rotulo: string }[] = [
  { fichero: "guion.pdf", rotulo: "Descargar PDF" },
  { fichero: "memoria.docx", rotulo: "Plantilla en Word" },
];

/**
 * F2.6 — guion de la oferta técnica por criterio (D33).
 *
 * Sólo esquema: puntos a cubrir por criterio, cada uno con sus citas al
 * pliego. Un punto sin cita se enseña **marcado** como «sin base en el
 * pliego», no se esconde: puede ser una buena idea, pero quien redacta tiene
 * que ver que es una propuesta y no una exigencia.
 *
 * Generarlo cuesta presupuesto de LLM de la organización, así que sólo se
 * pide con el botón. Cada cita abre la página del pliego (F2.5).
 */
export function GuionOfertaPanel({ licitacionId }: { licitacionId: string }) {
  const { guion, generar, obtenerFichero } = useGuionOferta(licitacionId);
  const documentos = useFactSheetDocumentos(licitacionId);
  const [cita, setCita] = React.useState<EvidenceRef | null>(null);
  const tituloId = React.useId();

  const nombreDoc = React.useCallback(
    (documentoId: number) => {
      const doc = documentos.data?.items.find((d) => d.id === documentoId);
      return doc ? (doc.filename ?? doc.tipo) : `Documento ${documentoId}`;
    },
    [documentos.data],
  );

  const descargar = () => {
    if (!guion) return;
    const blob = new Blob([guionAMarkdown(guion, nombreDoc)], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.download = `guion-oferta-${licitacionId.replace(/[^\w-]+/g, "_")}.md`;
    enlace.click();
    URL.revokeObjectURL(url);
  };

  // Los dos ficheros los compone la API a partir del guion **ya generado** (no
  // vuelve a llamar al LLM). Un 404 significa que el guion guardado no
  // corresponde al pliego vigente —cambió, o la caché caducó—: se dice así, no
  // como un error de exportación genérico.
  const [descargando, setDescargando] = React.useState<FicheroGuion | null>(null);
  const descargarFichero = async (fichero: FicheroGuion) => {
    setDescargando(fichero);
    const [prefijo, extension] = fichero === "guion.pdf" ? ["guion-oferta", "pdf"] : ["memoria-tecnica", "docx"];
    try {
      const blob = await obtenerFichero(fichero);
      descargarBlob(`${prefijo}-${licitacionId.replace(/[^\w-]+/g, "_")}.${extension}`, blob, "guion");
    } catch (e) {
      toast.error(fichero === "guion.pdf" ? "No se pudo descargar el PDF" : "No se pudo descargar la plantilla", {
        description:
          e instanceof ApiError && e.status === 404
            ? "El guion guardado ya no corresponde al pliego vigente. Vuelve a generarlo y descárgalo."
            : getErrorMessage(e, "accion"),
      });
    } finally {
      setDescargando(null);
    }
  };

  const error = generar.error;
  // El 429 trae en su `detail` cuándo vuelve a haber presupuesto: es lo que
  // hay que leer. El resto, con el mensaje humano de siempre.
  const mensajeError =
    error instanceof ApiError && error.status === 429
      ? `Presupuesto de IA agotado: ${error.message}`
      : error
        ? getErrorMessage(error, "accion")
        : null;
  const criterios = guion?.criterios ?? [];

  return (
    <section aria-labelledby={tituloId} className={cn(SUPERFICIE_PANEL, "mt-5 px-5 py-4")}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 id={tituloId} className="text-tf-body font-semibold">
            Guion de la oferta técnica
          </h3>
          <p className="text-tf-meta text-muted-foreground mt-1 max-w-prose">
            Esquema de puntos a cubrir por cada criterio de adjudicación, con citas al pliego. No redacta la oferta: la
            prosa la escribe el equipo.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {guion && criterios.length > 0 && (
            <>
              <Button size="sm" variant="outline" onClick={descargar}>
                <Download aria-hidden="true" />
                Descargar Markdown
              </Button>
              {FICHEROS.map(({ fichero, rotulo }) => (
                <Button
                  key={fichero}
                  size="sm"
                  variant="outline"
                  onClick={() => void descargarFichero(fichero)}
                  disabled={descargando !== null}
                >
                  {descargando === fichero ? (
                    <Loader2 className="animate-spin" aria-hidden="true" />
                  ) : (
                    <FileDown aria-hidden="true" />
                  )}
                  {rotulo}
                </Button>
              ))}
            </>
          )}
          <Button size="sm" variant="outline" onClick={() => generar.mutate()} disabled={generar.isPending}>
            {generar.isPending ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : guion ? (
              <RefreshCw aria-hidden="true" />
            ) : null}
            {generar.isPending ? "Generando…" : guion ? "Regenerar" : "Generar guion"}
          </Button>
        </div>
      </div>

      {mensajeError && (
        <PanelError variant="inline" title="No se pudo generar el guion" message={mensajeError} error={error} />
      )}

      {guion?.sin_guion && <PanelEmpty size="sm" title="Sin guion para este pliego" hint={guion.sin_guion} />}

      {guion?.citas_organizacion_fallidas && (
        <p className="text-tf-meta text-muted-foreground mt-3">
          No se pudieron consultar los documentos de tu organización. Regenera el guion para volver a intentarlo.
        </p>
      )}

      {criterios.length > 0 && (
        <ol className="mt-4 space-y-4" aria-live="polite">
          {criterios.map((criterio, i) => (
            <li key={`${criterio.criterio}-${i}`}>
              <h4 className="text-tf-body font-semibold">
                {criterio.criterio}
                {criterio.peso_pct != null && (
                  <span className="text-muted-foreground font-normal"> · {criterio.peso_pct} puntos</span>
                )}
              </h4>
              <ul className="border-divider mt-1.5 space-y-2 border-l pl-3">
                {(criterio.puntos ?? []).map((punto, j) => (
                  <li key={j} className="text-tf-body">
                    <p>
                      {punto.texto}{" "}
                      {punto.sin_base && (
                        <Badge variant="warning" size="sm">
                          Sin base en el pliego
                        </Badge>
                      )}
                    </p>
                    {(punto.evidencia ?? []).length > 0 && (
                      <div className="text-tf-meta mt-1 flex flex-wrap gap-x-3 gap-y-1">
                        {(punto.evidencia ?? []).map((evidencia, k) => (
                          <button
                            key={k}
                            type="button"
                            onClick={() => setCita(evidencia)}
                            className="text-primary font-medium hover:underline"
                          >
                            {nombreDoc(evidencia.documento_id)} · p. {evidencia.page_number}
                          </button>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              {/* Lo que el equipo ya escribió sobre este criterio: extractos de
                  sus documentos, no puntos del guion. */}
              <CitasOrganizacion citas={criterio.citas_organizacion ?? []} />
            </li>
          ))}
        </ol>
      )}

      {cita && (
        <PaginaPliegoDialog
          licitacionId={licitacionId}
          cita={cita}
          nombreDocumento={nombreDoc(cita.documento_id)}
          onClose={() => setCita(null)}
        />
      )}
    </section>
  );
}
