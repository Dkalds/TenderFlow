/** «¿Es esta tu empresa?»: qué llega marcado, qué se guarda de ello y qué correos salen. Puro. */
import type { Schemas } from "@/lib/api-types";
import type { PropuestaImportacion } from "../_hooks/use-importar-empresa";

type Propuesta = Schemas["PropuestaDePerfil"];

/** Las alertas que nacen con la empresa: `MAX_REGLAS_POR_DEFECTO` de `services/watchlist_rules.py`. */
const ALERTAS = 5;

export interface Marcas {
  tecnologias: string[];
  comunidades: boolean;
  importe: boolean;
  referencias: boolean;
  /** Que se declare, sea lo que sea: «No es pyme» también es un dato. */
  pyme: boolean;
}

/** Donde trabaja de verdad: un contrato suelto en otra comunidad no cuenta. */
export const comunidadesDe = (propuesta: Propuesta): string[] =>
  propuesta.comunidades.filter(({ marcada }) => marcada).map(({ ccaa }) => ccaa);

/** Lo que acota lo que se ve llega sin marcar, menos las tecnologías: dejaría fuera lo que podría ganar. */
export const marcasDe = (propuesta: Propuesta | null): Marcas => ({
  tecnologias: propuesta?.tecnologias.map(({ tecnologia }) => tecnologia) ?? [],
  comunidades: false,
  importe: false,
  referencias: Boolean(propuesta?.referencias.length),
  pyme: typeof propuesta?.es_pyme === "boolean",
});

export function loConfirmado(
  nif: string | null,
  nombre: string,
  propuesta: Propuesta | null,
  marcas: Marcas,
): PropuestaImportacion {
  return {
    nif,
    razon_social: propuesta?.empresa ?? nombre,
    tecnologias: marcas.tecnologias,
    referencias: marcas.referencias ? (propuesta?.referencias ?? []) : [],
    ...(propuesta && marcas.comunidades && { ccaas: comunidadesDe(propuesta) }),
    ...(propuesta?.importe_min && marcas.importe && { importe_min: propuesta.importe_min }),
    ...(typeof propuesta?.es_pyme === "boolean" && marcas.pyme && { datos_licitador: { pyme: propuesta.es_pyme } }),
  };
}

/** Lo que va a llegar por correo, dicho antes de confirmar. */
export function textoAlerta(tecnologias: number): string | null {
  if (!tecnologias) return null;
  return `Cada mañana, un correo con lo nuevo de ${tecnologias > ALERTAS ? "las cinco primeras" : "esto"}.`;
}
