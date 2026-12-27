"use client";

/**
 * En el kit de presentación, el documento de la biblioteca que parece responder
 * a lo que pide el pliego (CU-45). Solo lo ofrece: añadirlo lo copia entre los
 * adjuntos y no marca nada como listo, que es decisión de quien prepara la oferta.
 */
import { UsarDocumento } from "@/components/pursuits/anadir-de-biblioteca";
import { useBiblioteca } from "@/hooks/use-biblioteca";
import { usePuedeEscribir } from "@/hooks/use-organization";
import { usePursuitAdjuntos } from "@/hooks/use-pursuit-adjuntos";
import { documentosQueCasan, type DocumentoBiblioteca } from "@/lib/biblioteca";

export function SugerenciaBiblioteca({
  pursuitId,
  organizationId,
  pedido,
}: {
  pursuitId: number;
  organizationId: number;
  /** El nombre del documento tal como lo pide el pliego. */
  pedido: string;
}) {
  const puedeEscribir = usePuedeEscribir();
  const { data } = useBiblioteca(organizationId);
  if (!puedeEscribir || !data) return null;
  const candidatos = documentosQueCasan(pedido, data);
  // Aparte para que los adjuntos solo se pidan cuando hay algo que ofrecer.
  return candidatos.length > 0 ? <Candidatos pursuitId={pursuitId} candidatos={candidatos} /> : null;
}

function Candidatos({ pursuitId, candidatos }: { pursuitId: number; candidatos: DocumentoBiblioteca[] }) {
  const adjuntos = usePursuitAdjuntos(pursuitId);
  const presentes = new Set(adjuntos.data?.map((adjunto) => adjunto.sha256));
  return (
    <ul className="mt-1 space-y-1" aria-label="Podría servir de la biblioteca">
      {candidatos.map((documento) => (
        <li key={documento.id} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-tf-meta">
          <span className="min-w-0 break-words">
            <span className="text-muted-foreground">En la biblioteca: </span>
            {documento.titulo}
          </span>
          <UsarDocumento pursuitId={pursuitId} documento={documento} yaEsta={presentes.has(documento.sha256)} />
        </li>
      ))}
    </ul>
  );
}
