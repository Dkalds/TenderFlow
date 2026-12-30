import { ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import type { DocumentoSummary, EvidenceRef } from "@/lib/api-types";
import { urlHttp } from "@/lib/url-http";

/** Etiqueta y enlace de una cita, resueltos contra los metadatos del documento.
 *
 *  Sin el índice (aún cargando, o fila purgada) se degrada al id interno, que
 *  al menos es estable. El enlace añade `#page=N`: los visores de PDF del
 *  navegador lo respetan y abren el documento por la página citada. */
function presentarCita(cita: EvidenceRef, docsById: Map<number, DocumentoSummary>) {
  const doc = docsById.get(cita.documento_id);
  return {
    label: `${doc ? (doc.filename ?? doc.tipo) : `Documento ${cita.documento_id}`} · página ${cita.page_number}`,
    href: doc && urlHttp(doc.uri) ? `${doc.uri}#page=${cita.page_number}` : null,
  };
}

/** Las citas del pliego que respaldan un dato, plegadas bajo su `rotulo`. */
export function CitasPliego({
  citas,
  docsById,
  rotulo,
  className,
  onVerPagina,
}: {
  citas: EvidenceRef[];
  docsById: Map<number, DocumentoSummary>;
  rotulo: string;
  className: string;
  /** Abre la página del pliego con la cita resaltada; sin él no se ofrece. */
  onVerPagina?: (cita: EvidenceRef) => void;
}) {
  return (
    <details className={className}>
      <summary className="text-primary cursor-pointer font-medium hover:underline">{rotulo}</summary>
      <ul className="border-divider mt-2 space-y-2 border-l pl-3">
        {citas.map((cita, index) => {
          const fuente = presentarCita(cita, docsById);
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
              {/* F2.5 — sin salir de la ficha: el enlace de arriba lleva al
                  portal, que no siempre responde y nunca marca el fragmento. */}
              {onVerPagina && (
                <button
                  type="button"
                  onClick={() => onVerPagina(cita)}
                  className="text-primary mt-1 inline-flex items-center gap-1 font-medium hover:underline"
                >
                  Ver la cita en su página
                </button>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}
