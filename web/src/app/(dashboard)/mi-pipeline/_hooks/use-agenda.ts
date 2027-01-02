"use client";

/**
 * Datos, carriles, filtro, selección y teclado de la agenda.
 *
 * La API fusiona, ordena y clasifica (`GET /pursuits/agenda`); aquí viven
 * el carril activo, el contador que filtra, la fila seleccionada y el teclado
 * —J/K recorren, S sigue, X descarta, C completa la tarea, ⏎ abre—. Lo que
 * esos gestos hacen, que es lo mismo que hacen los botones de cada fila, está
 * en `use-agenda-acciones.ts`.
 *
 * **El carril, el filtro y `solo_mios` viven en la URL** (`?carril=`,
 * `?filtro=`, `?mios=1`), no en `useState`: la agenda es una pantalla que se
 * pasa por chat («mira lo que tengo sin triar»), y un estado que sólo existe en
 * memoria convierte ese enlace en «la agenda, pero por donde tú entres». Se
 * escriben con `replace` porque cambiar de carril no es navegar: llenar el
 * historial de carriles deja el botón «atrás» inservible. Y se escriben sin
 * pasar por el servidor (`lib/url-superficial.ts`): la página es `"use client"`
 * y ningún Server Component lee esos parámetros. El carril y el filtro recortan
 * la respuesta de `/pursuits/agenda` que ya está en caché, y el cambio de
 * `mios` lo pide el propio `usePipelineAgenda` a la API.
 *
 * **El filtro no decide nada.** Qué filas cuentan en cada contador lo dice la
 * API en `item.cuenta_en`, con la misma regla con la que calcula el número;
 * aquí solo se dejan las que lo llevan.
 */

import * as React from "react";
import { useSearchParams } from "next/navigation";
import { teclaDeOtroControl } from "@/hooks/use-keyboard-shortcuts";
import { useFilters } from "@/lib/filters";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import { type PipelineAgendaItem, usePipelineAgenda } from "@/hooks/use-pursuits";
import {
  type AgendaContador,
  aunNoPideNada,
  type Carril,
  carrilDe,
  claveDe,
  esContador,
  esRevisionDeContrato,
} from "../_components/agenda/agenda-meta";
import { esFiltroDias, type FiltroDias } from "../_components/dias/reparto";
import { useModoInspector } from "../../radar/_hooks/use-media-query";
import { useAgendaAcciones } from "./use-agenda-acciones";

/** Ámbito de la agenda: varias tecnologías o CCAA, separadas por comas (OR). */
function listaDeAmbito(valores: string[]): string | null {
  return valores.length ? valores.join(",") : null;
}

export function useAgenda() {
  const params = useSearchParams();
  const filters = useFilters();
  // El backend acepta listas desde 2026-09-21: se manda **todo** el ámbito
  // elegido. Antes viajaba sólo el primer valor y la pantalla tenía que avisar
  // de que enseñaba menos de lo que el chip prometía.
  const tecnologia = listaDeAmbito(filters.tecnologias);
  const ccaa = listaDeAmbito(filters.ccaas);

  const soloMios = params.get("mios") === "1";

  const { data, dataUpdatedAt, isPending, error, refetch } = usePipelineAgenda({ soloMios, tecnologia, ccaa });

  // Cuándo llegó lo que se está viendo. Al cambiar de ámbito se sigue viendo la
  // respuesta anterior mientras llega la nueva, y React Query la fecha en 0.
  const [recibida, setRecibida] = React.useState(dataUpdatedAt);
  if (dataUpdatedAt && dataUpdatedAt !== recibida) setRecibida(dataUpdatedAt);

  /**
   * Sin reglas activas no puede llegar ninguna señal, así que no hay bandeja
   * que triar. `=== 0` y no «falsy»: una API anterior al campo no lo manda, y
   * ahí no se sabe — el carril se queda como estaba.
   */
  const sinReglas = data?.reglas_activas === 0;
  const carril: Carril = params.get("carril") === "triaje" && !sinReglas ? "triaje" : "compromisos";
  /** Por triar solo existe en la lista: una señal no tiene día en el que caer. */
  const enLista = params.get("lista") === "1" || carril === "triaje";
  const pedido = params.get("filtro");
  // El filtro es de los compromisos: en el triaje no hay contador que valga.
  const filtro: AgendaContador | null = carril === "compromisos" && esContador(pedido) ? pedido : null;
  /** Por días se puede además recortar a lo que hay que presentar o a las tareas; la lista no sabe. */
  const filtroDias: FiltroDias | null = esFiltroDias(pedido) ? pedido : null;

  const acciones = useAgendaAcciones();
  const { abrir, completarTarea, descartar, editable, seguir } = acciones;

  const { todos, contratosLejanos } = React.useMemo(() => {
    const recibidos = data?.items ?? [];
    const conAlgoQueHacer = recibidos.filter((item) => !aunNoPideNada(item));
    return { todos: conAlgoQueHacer, contratosLejanos: recibidos.length - conAlgoQueHacer.length };
  }, [data]);
  /** Los del primer carril, sin filtrar: por días, la tira y el titular cuentan todo lo que hay. */
  const compromisos = React.useMemo(() => todos.filter((item) => carrilDe(item) === "compromisos"), [todos]);
  const conteos = { compromisos: compromisos.length, triaje: todos.length - compromisos.length };
  const items = React.useMemo(
    () =>
      todos.filter((item) => carrilDe(item) === carril && (filtro == null || (item.cuenta_en ?? []).includes(filtro))),
    [todos, carril, filtro],
  );

  const [selected, setSelected] = React.useState(0);
  const activeIndex = Math.min(selected, Math.max(0, items.length - 1));
  const active: PipelineAgendaItem | undefined = items[activeIndex];

  /**
   * Petición de foco sobre el editor de próxima acción, como contador por fila.
   * Un booleano no serviría: pedirlo dos veces sobre la misma fila no cambiaría
   * el valor y el segundo clic no enfocaría nada.
   */
  const [focoAccion, setFocoAccion] = React.useState<{ clave: string; n: number } | null>(null);

  const escribirParams = React.useCallback((cambios: Record<string, string | null>) => {
    const search = queryActual();
    for (const [clave, valor] of Object.entries(cambios)) {
      if (valor) search.set(clave, valor);
      else search.delete(clave);
    }
    reemplazarQuery(search);
  }, []);

  const setCarril = React.useCallback(
    (next: Carril) => {
      setSelected(0);
      // Al triaje se llega sin filtro: un contador pulsado sobre una lista que
      // no filtra sería un botón encendido que no hace nada.
      escribirParams(next === "compromisos" ? { carril: null, lista: "1" } : { carril: next, filtro: null });
    },
    [escribirParams],
  );

  const verLista = React.useCallback(
    (si: boolean) =>
      // A la lista solo viaja el filtro que ella entiende.
      escribirParams(si ? { lista: "1", filtro } : { lista: null, carril: null }),
    [escribirParams, filtro],
  );

  const filtrar = React.useCallback((nuevo: FiltroDias | null) => escribirParams({ filtro: nuevo }), [escribirParams]);
  const verTodo = React.useCallback(() => escribirParams({ filtro: null, mios: null }), [escribirParams]);

  /** Pulsar un contador lo pone; pulsarlo otra vez lo quita. */
  const alternarFiltro = React.useCallback(
    (contador: AgendaContador) => {
      setSelected(0);
      // Desde «Por triar» vuelve a los compromisos sin salir de la lista.
      escribirParams({
        carril: null,
        filtro: filtro === contador ? null : contador,
        lista: enLista ? "1" : null,
      });
    },
    [enLista, escribirParams, filtro],
  );

  const alternarSoloMios = React.useCallback(() => {
    setSelected(0);
    escribirParams({ mios: soloMios ? null : "1" });
  }, [escribirParams, soloMios]);

  /** La `next_action` manual no tiene fila que completar: se edita a mano. */
  const editarAccion = React.useCallback((item: PipelineAgendaItem) => {
    setFocoAccion((previo) => ({ clave: claveDe(item), n: (previo?.n ?? 0) + 1 }));
  }, []);

  // Teclado: mismo contrato que el Radar, más `C` para cerrar la tarea activa.
  // Ignorado con el foco en un campo o dentro de un diálogo, que tienen sus
  // propias teclas. Tampoco en ficha móvil: ahí no se ve qué fila está
  // seleccionada, y `S` crearía una oportunidad a ciegas; ni en la vista por
  // días, que no tiene fila seleccionada.
  const conSeleccion = useModoInspector() !== "tarjeta" && enLista;
  React.useEffect(() => {
    if (!conSeleccion) return;
    const onKey = (event: KeyboardEvent) => {
      // El destino puede no ser un elemento (`window`, el documento): ahí no
      // hay foco en ningún control y el atajo es de la lista.
      const target = event.target instanceof HTMLElement ? event.target : null;
      const tag = target?.tagName ?? "";
      if (teclaDeOtroControl(event)) return;
      if (!items.length) return;
      const key = event.key.toLowerCase();
      if (key === "j" || event.key === "ArrowDown") {
        event.preventDefault();
        setSelected((current) => Math.min(current + 1, items.length - 1));
      } else if (key === "k" || event.key === "ArrowUp") {
        event.preventDefault();
        setSelected((current) => Math.max(current - 1, 0));
      } else if (!editable && ["s", "x", "c"].includes(key)) {
        return;
      } else if (key === "s") {
        event.preventDefault();
        if (active && (active.kind === "senal" || active.kind === "renovacion")) void seguir(active);
      } else if (key === "x") {
        event.preventDefault();
        if (active && active.kind === "senal") descartar(active);
      } else if (key === "c") {
        event.preventDefault();
        if (active?.kind !== "tarea") return;
        if (esRevisionDeContrato(active)) abrir(active);
        else if (active.tarea_id == null) editarAccion(active);
        else completarTarea(active);
      } else if (event.key === "Enter") {
        // ⏎ con el foco en un botón o un enlace es de ese control. Se escucha
        // en `window`, así que sin esta salvedad pulsarlo sobre un contador o
        // sobre «Solo míos» abría la ficha de la fila seleccionada. Las filas
        // (`role="button"`) tienen su propio ⏎: abren la fila enfocada, que no
        // siempre es la activa.
        if (tag === "BUTTON" || tag === "A" || target?.getAttribute("role") === "button") return;
        event.preventDefault();
        if (active) abrir(active);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [abrir, active, completarTarea, conSeleccion, descartar, editable, editarAccion, items.length, seguir]);

  return {
    ...acciones,
    data,
    recibida,
    // `isPending` y no `isLoading`: mientras la organización activa no está
    // resuelta la consulta sigue retenida, sin fetch en vuelo, y la agenda
    // tiene que seguir enseñando su esqueleto en vez de su estado vacío.
    isLoading: isPending,
    error,
    refetch,
    items,
    compromisos,
    enLista,
    verLista,
    conteos,
    contratosLejanos,
    carril,
    setCarril,
    sinReglas,
    filtro,
    alternarFiltro,
    filtroDias,
    filtrar,
    verTodo,
    /** El ámbito de arriba recorta la agenda: una vacía puede no estarlo. */
    conAmbito: tecnologia != null || ccaa != null,
    activeIndex,
    active,
    setSelected,
    soloMios,
    alternarSoloMios,
    editarAccion,
    focoAccion: active && focoAccion?.clave === claveDe(active) ? focoAccion.n : 0,
  };
}

export type Agenda = ReturnType<typeof useAgenda>;
