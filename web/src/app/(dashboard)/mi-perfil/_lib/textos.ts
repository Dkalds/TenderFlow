/** Lo que «Qué busco» dice de una licitación y de lo que conviene afinar. */

import type { Schemas } from "@/lib/api-types";
import { daysLeft, formatCompactCurrency } from "@/lib/utils";

export type Encaje = Schemas["EncajeLicitacion"];
export type Arreglo = Schemas["ArregloDelPerfil"];
export type Hallazgo = Schemas["Hallazgo"];

const lista = new Intl.ListFormat("es", { type: "conjunction" });

/** «queda 1 día», «cierra hoy», o "" sin plazo publicado. */
export function plazoEnFrase(fechaLimite: string | null | undefined): string {
  const dias = daysLeft(fechaLimite);
  if (dias === null) return "";
  if (dias < 0) return "cerrada";
  if (dias === 0) return "cierra hoy";
  return dias === 1 ? "queda 1 día" : `quedan ${dias} días`;
}

/** «1,2 M € · quedan 5 días». */
export function importeYPlazo(importe: number | null | undefined, fechaLimite: string | null | undefined): string {
  return [importe ? formatCompactCurrency(importe) : "Sin importe", plazoEnFrase(fechaLimite)]
    .filter(Boolean)
    .join(" · ");
}

/** Que no salga en el Radar por algo que el perfil no arregla. */
const FUERA: Record<NonNullable<Encaje["fuera"]>, string> = {
  cerrada: "Ya está cerrada, así que no sale en tu Radar.",
  ambito: "Tu organización no sigue esta tecnología, así que no sale en tu Radar.",
  descartada: "La descartaste, así que no sale en tu Radar.",
  con_oportunidad: "Ya la lleva tu equipo como oportunidad.",
};

/** Por qué es para ti, o por qué no. */
export function veredicto(e: Encaje): string {
  if (e.fuera) return FUERA[e.fuera];
  const por = lista.format([...e.palabras, ...e.cpvs.map((codigo) => `el CPV ${codigo}`)]);
  switch (e.encaje) {
    case "para_ti":
      return `Es para ti, por ${por}.`;
    case "sin_coincidencia":
      return "No lleva ninguna de tus palabras ni tus CPV.";
    case "zona":
      return `Es de ${e.ccaa}, fuera de donde trabajas.`;
    case "importe_max":
      return `Encaja por ${por}, pero pasa de tu máximo.`;
    case "importe_min":
      return `Encaja por ${por}, pero no llega a tu mínimo.`;
    case "excluida":
      return `La quita «${e.excluida}», que no quieres ver.`;
  }
}

export function rotuloDeArreglo({ campo, valor }: Arreglo): string {
  const importe = typeof valor === "number" ? formatCompactCurrency(valor) : null;
  switch (campo) {
    case "palabra":
      return `Añadir ${valor}`;
    case "cpv":
      return "Añadir su CPV";
    case "ccaa":
      return "Añadirla";
    case "importe_max":
      return importe ? `Subirlo a ${importe}` : "Quitar el máximo";
    case "importe_min":
      return importe ? `Bajarlo a ${importe}` : "Quitar el mínimo";
    case "excluida":
      return "Volver a verla";
  }
}

/** Qué se ha visto, con qué cifras y qué hace su botón. */
export function textoDeHallazgo(h: Hallazgo, paraTi: number): { titulo: string; detalle: string; accion: string } {
  switch (h.codigo) {
    case "palabra_amplia":
      return {
        titulo: `«${h.termino}» trae de todo`,
        detalle: `${h.cuenta} de tus ${paraTi} entran solo por esa palabra.`,
        accion: "Quitarla",
      };
    case "importe_max_corto":
      return {
        titulo: `Tu máximo deja fuera ${h.cuenta} de ${h.termino}`,
        detalle: `${(h.ejemplos ?? [])
          .map(({ organo_contratacion, importe }) => `${organo_contratacion}, ${formatCompactCurrency(importe)}`)
          .join("; ")}.`,
        accion: h.subir_a ? `Subir a ${formatCompactCurrency(h.subir_a)}` : "Quitar el máximo",
      };
    case "palabra_sin_abiertas":
      return {
        titulo: `«${h.termino}» hoy no trae nada`,
        detalle:
          h.cuenta === 0
            ? "Ninguna abierta la lleva en el título."
            : `${h.cuenta === 1 ? "Salió 1" : `Salieron ${h.cuenta}`} en el último año.`,
        accion: "Avisarme",
      };
  }
}
