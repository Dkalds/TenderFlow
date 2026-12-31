/** Las cinco vistas de la ficha: una pregunta cada una, en el orden del trabajo. */
export const VISTAS = ["resumen", "encaje", "precio", "oferta", "expediente"] as const;
export type Vista = (typeof VISTAS)[number];

export const NOMBRE_VISTA: Record<Vista, string> = {
  resumen: "Resumen",
  encaje: "Encaje",
  precio: "Precio",
  oferta: "Oferta",
  expediente: "Expediente",
};

/** `#tareas-oferta`: la enlazan la carga del equipo y el plan de Dirección. */
export const ANCLA_TAREAS = "tareas-oferta";

/** Las pestañas de antes: hay enlaces guardados y avisos ya enviados que las nombran. */
const DE_ANTES = new Map<string | null, Vista>([
  ["pliego", "encaje"],
  ["adjuntos", "oferta"],
]);

/** Adónde lleva `?tab=`. La conversación no es una vista: se abre encima de la que haya. */
export function lugarDe(tab: string | null): { vista: Vista; conversacion: boolean } {
  const vista = VISTAS.find((candidata) => candidata === tab) ?? DE_ANTES.get(tab) ?? "resumen";
  return { vista, conversacion: tab === "conversacion" };
}
