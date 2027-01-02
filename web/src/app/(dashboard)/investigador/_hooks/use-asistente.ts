"use client";

/**
 * El Investigador y el asistente único: sobre qué responde y con qué ajustes.
 *
 * Hasta 2026-10 el Investigador tenía su propio chat al lado de la lista, con
 * su conversación. Hoy abre el asistente de toda la consola
 * (`lib/asistente-store.ts`) con su contexto: todas las licitaciones, los
 * contratos de la pregunta en pantalla o hasta tres resultados marcados en la
 * lista (el asistente lee entonces sus pliegos
 * y cita de dónde saca cada dato), y sus ajustes —modelo, contexto, ámbito,
 * «tal cual» y los filtros quitados—. El alcance es de cada pregunta, así que marcar o desmarcar no
 * reinicia la conversación; y como el panel no es modal, se marca con él
 * abierto y la siguiente pregunta ya va sobre lo marcado.
 */

import { useCallback, useEffect, useMemo } from "react";
import type { FiltrosCorpus, OpcionesCorpus } from "@/lib/api-types";
import {
  MAX_EXPEDIENTES_ASISTENTE,
  useAsistente,
  type ExpedienteContexto,
  type OpcionesAsistente,
} from "@/lib/asistente-store";
import type { Ficha } from "../_lib/ficha";
import type { InvestigadorConfig, SearchResult } from "../_lib/types";

export { MAX_EXPEDIENTES_ASISTENTE };

/**
 * Expedientes de contexto que admite una pregunta sobre todas las licitaciones
 * (`top_k` de `POST /ask`). «Resultados» llega a 50 para la lista; mandar ese
 * número al asistente era un 422.
 */
const MAX_CONTEXTO_ASISTENTE = 20;

/** Un resultado marcado para preguntarle al asistente por él. */
export type ExpedienteMarcado = ExpedienteContexto;
/** Lo que hace falta para marcarlo: vale para las dos listas, la de palabras y la de preguntas. */
export type Marcable = Pick<SearchResult, "id_externo" | "titulo">;

const SIN_MARCAR: ExpedienteMarcado[] = [];

/** Lo que cambia la lectura de la frase; vacío, se lee entera. */
export type LecturaDeFrase = Pick<OpcionesCorpus, "interpretar" | "omitir">;
const LEER_ENTERA: LecturaDeFrase = {};

export interface AsistenteInvestigador {
  /** Lo que acota la respuesta si no hay nada marcado. */
  corpus: OpcionesCorpus;
  /** Pregunta sobre lo marcado (o sobre todo, si no hay nada). Con `nueva`, en una conversación nueva. */
  preguntar: (pregunta: string, opciones?: { nueva?: boolean }) => void;
  /** Pregunta sobre todas las licitaciones, en una conversación nueva. */
  preguntarSobreTodo: (pregunta: string) => void;
  /** Abre el asistente sobre lo marcado, sin preguntar nada todavía. */
  abrir: () => void;
  seleccion: ExpedienteMarcado[];
  alternarSeleccion: (resultado: Marcable) => void;
  quitarSeleccion: (id: string) => void;
  soltarSeleccion: () => void;
  /** Ya hay tres marcados: no cabe otro. */
  seleccionLlena: boolean;
}

export function useAsistenteInvestigador({
  config,
  filtros,
  lectura,
  ficha,
}: {
  config: InvestigadorConfig;
  filtros: FiltrosCorpus;
  /** Cómo se lee la frase de la consulta actual: «tal cual» y lo que se quitó. Estable. */
  lectura: LecturaDeFrase;
  /** Los filtros de la pregunta en pantalla: responde de sus contratos, no del ámbito. Estable. */
  ficha: Ficha | null;
}): AsistenteInvestigador {
  const contexto = useAsistente((s) => s.contexto);
  const abrirAsistente = useAsistente((s) => s.abrir);
  const alternarExpediente = useAsistente((s) => s.alternarExpediente);
  const quitarExpediente = useAsistente((s) => s.quitarExpediente);
  const soltarExpedientes = useAsistente((s) => s.soltarExpedientes);
  const fijarOpciones = useAsistente((s) => s.fijarOpciones);

  // Solo es selección del Investigador lo que marcó el Investigador: el
  // expediente de una ficha abierta antes no aparece marcado en la lista.
  const seleccion = contexto.origen === "investigador" ? contexto.expedientes : SIN_MARCAR;

  const corpusCon = useCallback(
    // Una ficha a la que se le quitó todo no acota nada.
    (como: LecturaDeFrase): OpcionesCorpus =>
      ficha && Object.keys(ficha).length > 0 ? { ficha } : { ...filtros, ...como },
    [filtros, ficha],
  );
  const opcionesCon = useCallback(
    (como: LecturaDeFrase): OpcionesAsistente => ({
      model: config.model || undefined,
      topK: Math.min(config.topK, MAX_CONTEXTO_ASISTENTE),
      extras: corpusCon(como),
    }),
    [config.model, config.topK, corpusCon],
  );

  // Los ajustes siguen a la pantalla mientras el contexto del asistente sea del
  // Investigador. Sin esto solo se fijaban al abrir o al marcar, y la pregunta
  // de seguimiento que se escribe en el panel salía con el modelo, el ámbito o
  // el «tal cual» de antes de cambiarlos. `fijarOpciones` no hace nada si el
  // contexto es de otra pantalla.
  useEffect(() => {
    fijarOpciones("investigador", opcionesCon(lectura));
  }, [fijarOpciones, opcionesCon, lectura]);

  const enviar = useCallback(
    (pregunta: string, expedientes: ExpedienteMarcado[], nueva: boolean, como: LecturaDeFrase) => {
      if (!pregunta.trim()) return;
      abrirAsistente({
        contexto: { expedientes, origen: "investigador" },
        opciones: opcionesCon(como),
        pregunta,
        nueva,
      });
    },
    [abrirAsistente, opcionesCon],
  );

  const preguntar = useCallback(
    (pregunta: string, opcionesDeEnvio?: { nueva?: boolean }) =>
      enviar(pregunta, seleccion, Boolean(opcionesDeEnvio?.nueva), lectura),
    [enviar, seleccion, lectura],
  );

  // La pregunta que llega de la caja de arriba es una consulta nueva, y una
  // consulta nueva se vuelve a leer: «tal cual» y los filtros quitados eran
  // decisiones sobre la anterior. Si las heredara, la lista se buscaría leyendo
  // los filtros de la frase y la respuesta, sin leerlos.
  const preguntarSobreTodo = useCallback((pregunta: string) => enviar(pregunta, [], true, LEER_ENTERA), [enviar]);

  const abrir = useCallback(
    () =>
      abrirAsistente({
        contexto: { expedientes: seleccion, origen: "investigador" },
        opciones: opcionesCon(lectura),
      }),
    [abrirAsistente, seleccion, opcionesCon, lectura],
  );

  const alternarSeleccion = useCallback(
    (resultado: Marcable) => {
      alternarExpediente(
        { id: resultado.id_externo, titulo: resultado.titulo ?? resultado.id_externo },
        "investigador",
      );
      // Marcar no pasa por `abrir`: los ajustes tienen que viajar igual.
      fijarOpciones("investigador", opcionesCon(lectura));
    },
    [alternarExpediente, fijarOpciones, opcionesCon, lectura],
  );

  const quitarSeleccion = useCallback(
    (id: string) => {
      if (seleccion.some((s) => s.id === id)) quitarExpediente(id);
    },
    [quitarExpediente, seleccion],
  );

  const soltarSeleccion = useCallback(() => soltarExpedientes("investigador"), [soltarExpedientes]);

  return useMemo(
    () => ({
      corpus: corpusCon(lectura),
      preguntar,
      preguntarSobreTodo,
      abrir,
      seleccion,
      alternarSeleccion,
      quitarSeleccion,
      soltarSeleccion,
      seleccionLlena: seleccion.length >= MAX_EXPEDIENTES_ASISTENTE,
    }),
    [
      corpusCon,
      lectura,
      preguntar,
      preguntarSobreTodo,
      abrir,
      seleccion,
      alternarSeleccion,
      quitarSeleccion,
      soltarSeleccion,
    ],
  );
}
