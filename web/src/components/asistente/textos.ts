/** Lo que el asistente dice y propone según sobre qué responde. */

import type { ContextoAsistente } from "@/lib/asistente-store";

const PREGUNTAS_GENERALES = [
  "¿Cuáles son las licitaciones más recientes?",
  "¿Qué es un PCAP y qué contiene?",
  "¿Cómo funciona el procedimiento abierto simplificado?",
  "Licitaciones de S/4HANA con importe mayor a 500K",
];

const PREGUNTAS_LISTA = [
  "¿Qué empresas ganan más de estos contratos?",
  "¿Cuánto suma lo adjudicado?",
  "¿Qué piden los primeros de la lista?",
];

const PREGUNTAS_EXPEDIENTE = [
  "¿Qué solvencia técnica y económica exige?",
  "¿Cuáles son los criterios de adjudicación?",
  "¿Qué plazo de ejecución tiene?",
];

const PREGUNTAS_COMPARACION = [
  "¿Cuál exige más solvencia técnica?",
  "¿Qué plazo de ejecución tiene cada uno?",
  "¿En qué se diferencian sus criterios de adjudicación?",
];

/** `deUnaLista`: sin expedientes, responde de los contratos de una pregunta del Investigador. */
export function sugerencias({ expedientes }: ContextoAsistente, deUnaLista: boolean): string[] {
  if (expedientes.length === 0) return deUnaLista ? PREGUNTAS_LISTA : PREGUNTAS_GENERALES;
  return expedientes.length === 1 ? PREGUNTAS_EXPEDIENTE : PREGUNTAS_COMPARACION;
}

/** Qué hace el asistente con el contexto que tiene: la frase de la cabecera. */
export function descripcion({ expedientes }: ContextoAsistente, deUnaLista: boolean): string {
  if (expedientes.length === 0) {
    return deUnaLista
      ? "Pregunta sobre los contratos que cumplen tus filtros. Las cifras son de todos; de los primeros de la lista lee también el anuncio y un fragmento del pliego."
      : "Pregunta lo que quieras. Si hay licitaciones que vengan al caso, responde con ellas y las cita; si no, con conocimiento general.";
  }
  if (expedientes.length === 1) {
    return "Pregunta sobre esta licitación o pide su resumen. Si los pliegos están procesados, responde con su contenido y cita los fragmentos.";
  }
  return `Pregunta sobre los ${expedientes.length} expedientes a la vez: la respuesta cita cada dato con su expediente y la página del pliego de la que sale.`;
}

export function marcador({ expedientes }: ContextoAsistente): string {
  if (expedientes.length === 0) return "Escribe una pregunta…";
  if (expedientes.length === 1) return "Pregunta sobre esta licitación y sus pliegos…";
  return `Pregunta sobre los ${expedientes.length} expedientes…`;
}
