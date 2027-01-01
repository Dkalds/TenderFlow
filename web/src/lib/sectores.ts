import type { Schemas } from "@/lib/api-types";

/** El sector del organismo que compra, en palabras: los valores de `services/organos_adscripcion.py`. */
export const SECTOR: Record<NonNullable<Schemas["Ficha"]["sector"]>, string> = {
  administracion_general: "Administración general",
  defensa: "Defensa",
  seguridad: "Seguridad",
  economia: "Economía",
  medio_ambiente: "Medio ambiente",
  vivienda: "Vivienda",
  sanidad: "Sanidad",
  cultura: "Cultura",
  educacion: "Educación",
  proteccion_social: "Protección social",
  transporte: "Transporte",
  energia: "Energía",
  correos: "Correos",
  agua: "Agua",
};
