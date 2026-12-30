"use client";

import { ExternalLink } from "lucide-react";
import { AvisoPestanaNueva } from "@/components/ui/aviso-pestana-nueva";
import { useFactSheetDocumentos } from "@/hooks/use-tender-fact-sheet";
import { urlHttp } from "@/lib/url-http";

/**
 * El pliego vigente, para mirar a mano lo que no se localizó: el
 * administrativo, que es donde van criterios, garantías y solvencia, y si no,
 * el técnico. Sin ninguno que se pueda abrir no pinta nada.
 */
export function EnlaceAlPliego({ licitacionId }: { licitacionId: string }) {
  const { data } = useFactSheetDocumentos(licitacionId);
  const abribles = (data?.items ?? []).filter(
    (d) => !d.retirado_at && !d.sin_publicar && d.status !== "error" && urlHttp(d.uri),
  );
  const doc = abribles.find((d) => d.tipo === "legal") ?? abribles.find((d) => d.tipo === "technical");
  const enlace = urlHttp(doc?.uri);
  if (!doc || !enlace) return null;
  return (
    <a
      href={enlace}
      target="_blank"
      rel="noopener noreferrer"
      className="text-primary inline-flex items-center gap-1 font-medium whitespace-nowrap hover:underline"
    >
      {doc.tipo === "legal" ? "Abrir el pliego administrativo" : "Abrir el pliego técnico"}
      <ExternalLink className="h-3 w-3 shrink-0" aria-hidden="true" />
      <AvisoPestanaNueva />
    </a>
  );
}
