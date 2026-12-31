"use client";

import * as React from "react";
import { Download, FileDown, Loader2 } from "lucide-react";
import { CitasOrganizacion } from "@/components/pursuits/citas-organizacion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { guionAMarkdown, type FicheroGuion, type GuionOferta } from "@/hooks/use-guion-oferta";
import { ApiError } from "@/lib/api-client";
import type { EvidenceRef } from "@/lib/api-types";
import { descargarBlob } from "@/lib/export";
import { getErrorMessage } from "@/lib/query-feedback";
import { toast } from "@/lib/toast";

/** El guion ya generado: llevárselo y leerlo, criterio a criterio. */

const FICHEROS: { fichero: FicheroGuion; rotulo: string }[] = [
  { fichero: "guion.pdf", rotulo: "Descargar PDF" },
  { fichero: "memoria.docx", rotulo: "Plantilla en Word" },
];

export function AccionesDelGuion({
  guion,
  licitacionId,
  nombreDoc,
  obtenerFichero,
  children,
}: {
  guion: GuionOferta;
  licitacionId: string;
  nombreDoc: (documentoId: number) => string;
  obtenerFichero: (fichero: FicheroGuion) => Promise<Blob>;
  /** El botón de rehacerlo. */
  children: React.ReactNode;
}) {
  const sufijo = licitacionId.replace(/[^\w-]+/g, "_");
  const descargar = () => {
    const blob = new Blob([guionAMarkdown(guion, nombreDoc)], {
      type: "text/markdown;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.download = `guion-oferta-${sufijo}.md`;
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
      descargarBlob(`${prefijo}-${sufijo}.${extension}`, blob, "guion");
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

  return (
    <div className="flex flex-wrap gap-2">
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
      <Button size="sm" variant="outline" onClick={descargar}>
        <Download aria-hidden="true" />
        Descargar Markdown
      </Button>
      {children}
    </div>
  );
}

/** Un bloque por criterio, con sus puntos y la página que respalda cada uno. */
export function Guion({
  criterios,
  nombreDoc,
  verCita,
}: {
  criterios: NonNullable<GuionOferta["criterios"]>;
  nombreDoc: (documentoId: number) => string;
  verCita: (cita: EvidenceRef) => void;
}) {
  return (
    <ol className="divide-divider border-divider mt-4 divide-y border-t" aria-live="polite">
      {criterios.map((criterio, i) => (
        <li key={`${criterio.criterio}-${i}`} className="py-4 last:pb-0">
          <div className="flex items-baseline justify-between gap-4">
            <h4 className="text-tf-body font-semibold">{criterio.criterio}</h4>
            {criterio.peso_pct != null && (
              <span className="tf-tnum text-tf-meta text-muted-foreground flex-none">{criterio.peso_pct} puntos</span>
            )}
          </div>
          <ul className="mt-2 space-y-2">
            {(criterio.puntos ?? []).map((punto, j) => (
              <li key={j} className="text-tf-body flex gap-2">
                <span aria-hidden="true" className="bg-muted-foreground/60 mt-2 h-1 w-1 flex-none rounded-full" />
                <div className="min-w-0">
                  <p className="max-w-prose text-pretty">
                    {punto.texto}{" "}
                    {punto.sin_base && (
                      <Badge variant="warning" size="sm">
                        Sin base en el pliego
                      </Badge>
                    )}
                  </p>
                  {(punto.evidencia ?? []).length > 0 && (
                    <div className="text-tf-meta mt-0.5 flex flex-wrap gap-x-3 gap-y-1">
                      {(punto.evidencia ?? []).map((evidencia, k) => (
                        <button
                          key={k}
                          type="button"
                          onClick={() => verCita(evidencia)}
                          className="text-primary font-medium hover:underline"
                        >
                          {nombreDoc(evidencia.documento_id)} · p. {evidencia.page_number}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </li>
            ))}
          </ul>
          {/* Lo que el equipo ya escribió sobre este criterio: extractos de
              sus documentos, no puntos del guion. */}
          <CitasOrganizacion citas={criterio.citas_organizacion ?? []} />
        </li>
      ))}
    </ol>
  );
}
