"use client";

/**
 * Estado y llamadas de la consola del Investigador.
 *
 * Una sola caja. Lo que se escribe siempre se busca
 * (`POST /api/v1/search/semantic`) y, si además es una pregunta, la responde
 * el asistente único de la consola, que se abre a un lado sin tapar la lista
 * (`use-asistente.ts`).
 *
 * - **La consulta vive en la URL** (`?consulta=`) y sus resultados en la caché
 *   de React Query, con la petición entera en la clave. Abrir una ficha y
 *   volver encuentra la lista donde estaba; antes era estado local y se perdía.
 * - **El ámbito** de la barra viaja igual a la lista y al asistente.
 * - Los ajustes se leen de `localStorage` tras el montaje (`use-ajustes.ts`) y
 *   la búsqueda espera a tenerlos.
 * - **Con las preguntas encendidas** (`use-conversacion.ts`) la frase no se
 *   busca: se convierte en una ficha de filtros y responde ella. La búsqueda de
 *   antes queda para «Buscar como palabras» y para cuando la IA no está.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FiltrosCorpus } from "@/lib/api-types";
import { useAskModels } from "@/hooks/use-ask";
import type { PaginasPliego } from "../_lib/mural";
import { MAX_RESULTADOS } from "../_lib/paginas";
import { useParametros } from "../_lib/parametros";
import { esPregunta } from "../_lib/pregunta";
import { FUENTE_CON_SIGNIFICADO } from "../_lib/source-label";
import type { Filtro, Interpretacion, InvestigadorConfig, Orden, SearchResult } from "../_lib/types";
import { useAjustes } from "./use-ajustes";
import { useAmbitoBusqueda } from "./use-ambito-busqueda";
import { useAsistenteInvestigador, type ExpedienteMarcado, type LecturaDeFrase, type Marcable } from "./use-asistente";
import { useBusqueda } from "./use-busqueda";
import { useConversacion, type PreguntasInvestigador } from "./use-conversacion";

export { MAX_EXPEDIENTES_ASISTENTE, type ExpedienteMarcado } from "./use-asistente";

export interface UseInvestigadorResult {
  preguntas: PreguntasInvestigador;

  /** Lo que hay escrito en la caja. */
  texto: string;
  setTexto: (texto: string) => void;
  /** La consulta que se buscó: la de la URL. Vacía si aún no se ha buscado. */
  consulta: string;
  /** Busca lo escrito (o `override`) y, si es una pregunta, la responde. */
  submit: (override?: string) => void;

  /** `true` mientras llega la primera respuesta de una consulta. */
  loading: boolean;
  /**
   * `true` mientras se pide algo, también si ya hay una lista en pantalla: al
   * repetir la consulta o al pedir más. Es lo que dice el botón «Buscar».
   */
  buscando: boolean;
  /** Lo que lanzó la búsqueda, tal cual: `PanelError` saca de ahí el mensaje humano y el detalle técnico. */
  error: unknown;
  reintentar: () => void;
  searchResults: SearchResult[] | null;
  /** En qué páginas de sus pliegos está lo buscado, de los primeros que lo dicen ahí. */
  pliegos: PaginasPliego[];
  /** Fuente REAL de la última búsqueda, tal cual llega en la respuesta. */
  searchSource: string | null;
  /** Anuncios con todas las palabras, estén o no en la lista; `null` si la API no los contó. */
  total: number | null;
  /** Los filtros que salieron de la frase y se aplicaron. */
  interpretacion: Interpretacion | null;
  /** La búsqueda tenía más resultados de los que se enseñan. */
  hayMas: boolean;
  /** Pide la siguiente tanda; `null` si no hay más o ya se llegó al tope. */
  mostrarMas: (() => void) | null;
  /** La siguiente tanda, o la lista en otro orden, está en camino; la de antes sigue a la vista. */
  cargandoMas: boolean;
  /** La búsqueda se hizo con el texto tal cual, sin leer filtros en la frase. */
  talCual: boolean;
  /** Busca sin leer ningún filtro en la frase. */
  buscarTalCual: () => void;
  /** Se quitó algún filtro de la frase con su «×». */
  hayQuitados: boolean;
  /** Deja de aplicar un filtro de la frase, sin tocar los demás. */
  quitarFiltro: (filtro: Filtro) => void;
  /** Vuelve a leer la frase entera: deshace «tal cual» y los filtros quitados. */
  leerFrase: () => void;
  /** El orden de la lista: el elegido o, sin elegir, el que decía la frase. */
  orden: Orden;
  /** Reordena la búsqueda entera, no solo lo que hay en pantalla. */
  ordenar: (orden: Orden) => void;

  history: string[];
  config: InvestigadorConfig;
  updateConfig: (patch: Partial<InvestigadorConfig>) => void;
  models: string[] | undefined;
  /** Alguna respuesta combinó significado y texto: «Tipo de coincidencia» gobierna algo. */
  fusionDisponible: boolean;
  /** El ámbito de la barra, en palabras; vacío si no hay ninguno puesto. */
  ambito: string[];
  /** El ámbito que acota la búsqueda, tal como viaja; vacío si no se aplica. Lo usa «Crear alerta» para llevárselo. */
  filtros: FiltrosCorpus;

  /** Pregunta al asistente sobre lo marcado. Con `nueva`, en una conversación nueva. */
  preguntar: (pregunta: string, opciones?: { nueva?: boolean }) => void;
  /** Abre el asistente sobre lo marcado (o sobre todo), sin preguntar todavía. */
  abrirAsistente: () => void;
  /** Los resultados marcados: sobre ellos responde el asistente. Vacío: sobre todas las licitaciones. */
  seleccion: ExpedienteMarcado[];
  alternarSeleccion: (resultado: Marcable) => void;
  quitarSeleccion: (id: string) => void;
  /** Ya hay tres marcados: no cabe otro. */
  seleccionLlena: boolean;

  /**
   * `true` cuando no hay consulta que mostrar. La conversación no cuenta: vive
   * en el asistente, a un lado, y no ocupa la pantalla.
   */
  showEmpty: boolean;
}

export function useInvestigador(): UseInvestigadorResult {
  const [parametros, setParametros] = useParametros();
  const consulta = parametros.consulta.trim();
  const talCual = parametros.tal_cual === "1";
  const { sin, orden } = parametros;
  // La misma lectura va a la lista y al asistente. Por su clave estable: nuqs
  // da un array nuevo cuando cambia cualquier parámetro, y los efectos del
  // asistente dependen de este objeto.
  const sinClave = sin.join();
  const hayQuitados = sin.length > 0;
  const lectura = useMemo<LecturaDeFrase>(
    () => ({ ...(talCual && { interpretar: false }), ...(hayQuitados && { omitir: sin }) }),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- la lista entra por su clave estable
    [talCual, sinClave],
  );

  const [texto, setTexto] = useState(consulta);
  // Resultados pedidos de más con «Mostrar más», sobre los de «Resultados».
  const [extra, setExtra] = useState(0);
  // La caja sigue a la URL cuando esta cambia por fuera (atrás, adelante, un
  // enlace): se ajusta durante el render, sin un efecto que pinte dos veces.
  // Una consulta nueva vuelve a la primera tanda.
  const [consultaVista, setConsultaVista] = useState(consulta);
  if (consultaVista !== consulta) {
    setConsultaVista(consulta);
    setTexto(consulta);
    setExtra(0);
  }

  const { config, lista: ajustesListos, updateConfig, history, addHistory } = useAjustes();
  const [fusionDisponible, setFusionDisponible] = useState(false);
  // Se envió una frase sin saber todavía si las preguntas están encendidas.
  const [esperando, setEsperando] = useState(false);
  const enPantalla = useRef(true);
  useEffect(() => {
    enPantalla.current = true;
    return () => {
      enPantalla.current = false;
    };
  }, []);
  const { data: models } = useAskModels();

  const { ambito, filtros } = useAmbitoBusqueda(config.aplicarAmbito);

  const peticion = useMemo(
    () => ({
      q: consulta,
      top_k: Math.min(config.topK + extra, MAX_RESULTADOS),
      alpha: config.alpha,
      interpretar: true,
      ...lectura,
      ...(orden && { orden }),
      ...filtros,
    }),
    [consulta, config.topK, extra, config.alpha, lectura, orden, filtros],
  );

  const conversacion = useConversacion(texto, setTexto);
  const { preguntas } = conversacion;
  const { activas } = preguntas;
  const porPalabras = preguntas.modo === "palabras";
  const listo = ajustesListos && conversacion.lista;

  const busqueda = useBusqueda(peticion, { lista: listo && porPalabras, primeraTanda: config.topK });
  // Parada, la búsqueda conserva la lista de antes: no es la de esta pregunta.
  const encontrado = porPalabras ? busqueda.data : undefined;

  // A «Recientes» va lo que se pudo buscar (también desde la caché, para que
  // volver a una consulta la suba): una que falla no se queda ahí.
  const buscada = porPalabras ? busqueda.isSuccess && !busqueda.isPlaceholderData : conversacion.respondida;
  // «¿y solo en Madrid?» no dice nada sin lo que había antes.
  const suelta = preguntas.anteriores.length === 0;
  useEffect(() => {
    if (buscada && suelta && consulta) addHistory(consulta);
  }, [buscada, suelta, consulta, addHistory]);

  const searchSource = porPalabras ? (busqueda.data?.source ?? null) : null;
  // «Tipo de coincidencia» solo aparece cuando una respuesta ha combinado de
  // verdad significado y texto. Se queda puesto el resto de la visita: quien
  // lo mueve tiene que poder seguir viéndolo aunque la siguiente no combine.
  if (!fusionDisponible && searchSource === FUENTE_CON_SIGNIFICADO) setFusionDisponible(true);

  const asistente = useAsistenteInvestigador({ config, filtros, lectura });
  const { preguntarSobreTodo, soltarSeleccion } = asistente;

  // Una consulta nueva es otra investigación: los resultados marcados eran de
  // la lista anterior. Se suelta cuando cambia la consulta de la URL —también
  // con atrás y adelante— y no al pulsar «Buscar»: repetir la misma no cambia
  // la lista, y no tiene por qué borrar lo marcado. Solo si hay algo marcado:
  // una pregunta recién enviada sobre todas las licitaciones es del
  // Investigador y no se le quita el contexto.
  const consultaPrevia = useRef(consulta);
  const haySeleccion = asistente.seleccion.length > 0;
  useEffect(() => {
    if (consultaPrevia.current === consulta) return;
    consultaPrevia.current = consulta;
    if (haySeleccion) soltarSeleccion();
  }, [consulta, haySeleccion, soltarSeleccion]);

  const { refetch } = busqueda;
  const submit = (override?: string) => {
    const q = (override ?? texto).trim();
    if (!q || esperando) return;
    setTexto(q);
    if (conversacion.lista) {
      enviar(q, override === undefined, activas);
      return;
    }
    // Sin saber quién responde, la frase no va ni a la IA ni al asistente.
    setEsperando(true);
    void conversacion.esperar().then((encendidas) => {
      // Fuera de la pantalla, enviar escribiría la consulta en la dirección de otra.
      if (!enPantalla.current) return;
      setEsperando(false);
      enviar(q, override === undefined, encendidas);
    });
  };
  const enviar = (q: string, sigue: boolean, aLaIA: boolean) => {
    if (aLaIA) {
      // La respuesta va en la pantalla: el asistente no se abre solo.
      conversacion.preguntar(q, sigue);
      return;
    }
    if (q === consulta && !talCual && !hayQuitados) {
      void refetch();
    } else {
      // Se vuelve a leer la frase: «tal cual», los filtros quitados y el
      // orden eran decisiones sobre la consulta anterior.
      void setParametros({ consulta: q, tal_cual: null, sin: null, ...(q !== consulta && { orden: null }) });
    }
    // La pregunta va sobre todas las licitaciones, en una conversación
    // nueva; las de seguimiento se hacen desde el propio hilo.
    if (esPregunta(q)) preguntarSobreTodo(q);
  };

  const hayMas = Boolean(encontrado?.hay_mas);
  const mostrarMas = useCallback(() => setExtra((previo) => previo + config.topK), [config.topK]);

  return {
    preguntas,
    texto,
    setTexto,
    consulta,
    submit,
    // También mientras se leen los ajustes guardados: con una consulta en la
    // URL, ese instante es «buscando», no «sin nada que enseñar».
    loading: consulta.length > 0 && (busqueda.isLoading || !listo),
    buscando: esperando || (consulta.length > 0 && (busqueda.isFetching || !listo || conversacion.ocupada)),
    error: busqueda.error,
    reintentar: () => void refetch(),
    searchResults: encontrado?.hits ?? null,
    pliegos: encontrado?.pliegos ?? [],
    searchSource,
    total: encontrado?.total ?? null,
    interpretacion: encontrado?.interpretacion ?? null,
    hayMas,
    mostrarMas: hayMas && peticion.top_k < MAX_RESULTADOS ? mostrarMas : null,
    cargandoMas: busqueda.isPlaceholderData && busqueda.isFetching,
    talCual,
    // Los quitados se sueltan: «tal cual» ya no lee ninguno.
    buscarTalCual: () => void setParametros({ tal_cual: "1", sin: null }),
    hayQuitados,
    quitarFiltro: (filtro) => void setParametros({ sin: [...sin, filtro] }),
    leerFrase: () => void setParametros({ tal_cual: null, sin: null }),
    orden: orden ?? encontrado?.interpretacion?.orden ?? "relevancia",
    ordenar: (nuevo) => void setParametros({ orden: nuevo }),
    history,
    config,
    updateConfig,
    models,
    fusionDisponible,
    ambito,
    filtros,
    preguntar: asistente.preguntar,
    abrirAsistente: asistente.abrir,
    seleccion: asistente.seleccion,
    alternarSeleccion: asistente.alternarSeleccion,
    quitarSeleccion: asistente.quitarSeleccion,
    seleccionLlena: asistente.seleccionLlena,
    showEmpty: consulta.length === 0,
  };
}
