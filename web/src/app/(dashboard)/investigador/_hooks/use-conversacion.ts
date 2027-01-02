"use client";

/**
 * La conversación con el Investigador: cada frase parte de los filtros de la
 * anterior, y corregirlos no vuelve a pasar por la IA.
 *
 * Entera en la dirección —frase, frases anteriores y ficha—, para que «atrás»,
 * recargar o compartir el enlace den la misma pantalla.
 */

import { useMemo } from "react";
import { compactar, type Contrato, type Ficha } from "../_lib/ficha";
import { DE_CERO, useParametros } from "../_lib/parametros";
import {
  MAX_ANTERIORES,
  MIN_FRASE,
  usePregunta,
  usePreguntasActivas,
  type PeticionPregunta,
  type Respuesta,
} from "./use-preguntas";

export interface PreguntasInvestigador {
  /** La cuenta las tiene encendidas: la frase la lee la IA. */
  activas: boolean;
  /** Qué responde a la consulta en pantalla o, en blanco, a la siguiente. */
  modo: "pregunta" | "palabras";
  /** Por qué una pregunta acabó buscándose por palabras, si nadie lo pidió. */
  caida: string | null;
  respuesta: Respuesta | null;
  /** Los confirmados de todas las tandas pedidas. */
  contratos: Contrato[];
  /** Los filtros en pantalla: los que leyó la IA o los corregidos. */
  ficha: Ficha | null;
  anteriores: string[];
  /** Sin nada que enseñar todavía. */
  cargando: boolean;
  /** La IA está leyendo la frase, que tarda más que consultar. */
  leyendo: boolean;
  /** Llega otra respuesta; la de antes sigue a la vista. */
  actualizando: boolean;
  error: unknown;
  reintentar: () => void;
  /** Consulta estos filtros, sin la IA. */
  corregir: (ficha: Ficha) => void;
  mostrarMas: (() => void) | null;
  cargandoMas: boolean;
  /** Busca lo escrito en la caja sin que lo lea la IA. */
  comoPalabras: () => void;
  nueva: () => void;
}

interface Conversacion {
  preguntas: PreguntasInvestigador;
  /** Ya se sabe si están encendidas: hasta entonces no se busca nada. */
  lista: boolean;
  /** Dice si están encendidas en cuanto se sepa. */
  esperar: () => Promise<boolean>;
  /** Hay una petición en camino. */
  ocupada: boolean;
  /** La pregunta en pantalla tiene su respuesta. */
  respondida: boolean;
  /** `sigue`: lo escrito en la caja continúa la conversación; un ejemplo o una reciente empieza otra. */
  preguntar: (frase: string, sigue: boolean) => void;
}

export function useConversacion(texto: string, setTexto: (texto: string) => void): Conversacion {
  const [parametros, setParametros] = useParametros();
  const { antes, ficha: fichaUrl } = parametros;
  const consulta = parametros.consulta.trim();
  const { lista, activas, esperar } = usePreguntasActivas();

  const corregida = parametros.corregida === "1" && fichaUrl !== null;
  const sePregunta = activas && parametros.palabras !== "1" && consulta.length >= MIN_FRASE;
  let peticion: PeticionPregunta | null = null;
  if (sePregunta) {
    // Con la ficha corregida las frases no las lee la IA: dicen qué condiciones siguen sin filtrar.
    peticion = corregida
      ? { ficha: fichaUrl, anteriores: [...antes, consulta].slice(-MAX_ANTERIORES) }
      : { frase: consulta, ...(antes.length > 0 && { anteriores: antes }), ...(fichaUrl && { ficha: fichaUrl }) };
  }
  const pregunta = usePregunta(peticion);
  const respuesta = sePregunta ? pregunta.respuesta : null;
  const sinLectura = respuesta?.salida === "palabras";
  // Mientras llega una ficha corregida, la respuesta que sigue a la vista es de otra pregunta.
  const cayo = sinLectura && !pregunta.isPlaceholderData;
  // Una frase que se entendía sola empieza otra conversación: no «sigue a» la de antes.
  const hilo = respuesta?.otra_pregunta && !pregunta.isPlaceholderData ? [] : antes;
  const leida = respuesta?.ficha;
  // La misma mientras no llegue otra respuesta: el asistente la recibe en cada cambio.
  const compacta = useMemo(() => (leida ? compactar(leida) : null), [leida]);
  let ficha: Ficha | null = null;
  if (!corregida && compacta) ficha = compacta;
  // «Eso no se publica» y un fallo no traen filtros: siguen puestos los de antes.
  else if (corregida || respuesta || pregunta.error) ficha = fichaUrl;
  const reintentar = () => void (pregunta.isFetchNextPageError ? pregunta.fetchNextPage() : pregunta.refetch());

  return {
    lista,
    esperar,
    ocupada: pregunta.isFetching,
    respondida: pregunta.isSuccess && !pregunta.isPlaceholderData,
    preguntar: (frase, sigue) => {
      if (frase === consulta && sePregunta && !corregida) {
        reintentar();
        return;
      }
      // En una lista de palabras no hay filtros a la vista de los que partir.
      const base = sigue && sePregunta && !cayo ? (ficha ?? fichaUrl) : null;
      const frases = frase === consulta ? hilo : [...hilo, consulta];
      void setParametros({
        ...DE_CERO,
        consulta: frase,
        ...(base && { ficha: base, antes: frases.slice(-MAX_ANTERIORES) }),
      });
    },
    preguntas: {
      activas,
      // En blanco, lo siguiente que se escriba será una pregunta.
      modo: activas && !cayo && (sePregunta || !consulta) ? "pregunta" : "palabras",
      caida: cayo ? (respuesta?.motivo ?? "ia_no_disponible") : null,
      // Al corregir sigue a la vista lo que había, si eran resultados: un «eso no se publica», no.
      respuesta: sinLectura || (pregunta.isPlaceholderData && respuesta?.salida !== "resultado") ? null : respuesta,
      contratos: pregunta.contratos,
      ficha,
      anteriores: hilo,
      cargando: pregunta.isLoading,
      leyendo: !corregida && pregunta.isFetching && !pregunta.isFetchingNextPage,
      actualizando: pregunta.isPlaceholderData || pregunta.isRefetching,
      error: pregunta.error,
      reintentar,
      corregir: (nueva) => void setParametros({ ficha: compactar(nueva), corregida: "1", antes: hilo }),
      mostrarMas: pregunta.hasNextPage ? () => void pregunta.fetchNextPage() : null,
      cargandoMas: pregunta.isFetchingNextPage,
      comoPalabras: () => void setParametros({ ...DE_CERO, consulta: texto.trim() || consulta, palabras: "1" }),
      nueva: () => {
        setTexto("");
        void setParametros({ ...DE_CERO, consulta: null });
      },
    },
  };
}
