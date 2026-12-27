/**
 * Cómo se dice la vigencia de un documento de la organización.
 *
 * El estado y los días los calcula el servidor (`services/documentacion_caducidad`)
 * y aquí solo se redactan, para que el perfil de capacidad, la biblioteca y el kit
 * de una oferta digan lo mismo del mismo certificado.
 */
import type { Schemas } from "@/lib/api-types";
import { formatDate } from "@/lib/utils";

type Vigencia = Pick<Schemas["VigenciaDocumento"], "estado" | "dias_restantes" | "vigente_hasta">;
type Tono = "destructive" | "warning" | "success" | "neutral";

/** Qué se dice de cada estado, con su tono. */
export function estadoDeVigencia(vigencia: Vigencia): { texto: string; tono: Tono } {
  const dias = vigencia.dias_restantes;
  const fecha = formatDate(vigencia.vigente_hasta);
  switch (vigencia.estado) {
    case "caducado":
      return { texto: `Caducado el ${fecha}`, tono: "destructive" };
    case "caduca_pronto":
      if (dias === 0) return { texto: "Caduca hoy", tono: "warning" };
      if (dias === 1) return { texto: "Caduca mañana", tono: "warning" };
      return { texto: `Caduca en ${dias} días`, tono: "warning" };
    case "vigente":
      return { texto: `Vigente hasta el ${fecha}`, tono: "success" };
    case "sin_caducidad":
      return { texto: "Sin caducidad declarada", tono: "neutral" };
  }
}
