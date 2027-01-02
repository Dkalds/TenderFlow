"use client";

import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { parseAsString, useQueryStates } from "nuqs";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import type { Plazo } from "@/lib/plazo-licitaciones";
import { diaISO } from "@/lib/utils";
import { aplica, COLUMNAS, DIMENSION } from "../_lib/en-plazo/catalogo";
import { SIN_CIFRA } from "../_lib/en-plazo/columna";
import {
  conPlazo,
  escribirEstado,
  leerEstado,
  loQueAplica,
  PARAMETROS,
  sinRecordadas,
  type ColumnasRecordadas,
  type Estado,
  type Params,
} from "../_lib/en-plazo/estado";
import {
  diaNumero,
  filtrada,
  SIN_DATO,
  sinColumnas,
  type Columna,
  type Dimension,
  type Filtros,
} from "../_lib/en-plazo/filtros";
import { PARAMETROS_FILTROS } from "../_lib/en-plazo/filtros-url";
import type { RotuloValor } from "../_lib/en-plazo/orden";
import { cargarColumnas, recordarColumnas, restaurarColumnas, useColumnasRecordadas } from "./use-columnas-recordadas";
import { useEnPlazo, type EnPlazo } from "./use-en-plazo";

/** Lo que se abre junto a un control: uno a la vez en toda la pantalla. */
export type Contenido =
  | { tipo: "columna"; columna: Columna | "titulo"; soloFiltro?: boolean }
  | { tipo: "valor"; d: Dimension; valor: string }
  | { tipo: "anadir" }
  | { tipo: "etiqueta" }
  | { tipo: "agrupar" }
  | { tipo: "columnas" }
  | { tipo: "vistas" };

export interface Emergente {
  ancla: HTMLElement;
  contenido: Contenido;
}

/** Todo lo que comparten la banda, la cabecera, las filas y los menús de la lista. */
export interface Mesa extends EnPlazo {
  /** Hoy, en días desde 1970. */
  hoy: number;
  rotulo: RotuloValor;
  /** La vista, sin el orden, el grupo ni las columnas que no valen para este plazo. Sus filtros, todos los de la URL. */
  estado: Estado;
  /**
   * Los que se ven aplicados: los de la URL o, al arrastrar, los que quedarían. Sin los de
   * las columnas que `faltan` ni los `sobrantes`.
   */
  filtros: Filtros;
  /** Las columnas con un filtro que no vale para este plazo: el Score, en las cerradas. */
  sobrantes: readonly Columna[];
  /** Cambia algo de la vista. Se puede deshacer, y si es un filtro, también con «Atrás». */
  cambiar: (parcial: Partial<Estado>) => void;
  /** Pone estos filtros y, si se dice, enseña otro plazo. */
  filtrar: (filtros: Filtros, plazo?: Plazo) => void;
  /** Sustituye los filtros que se acaban de poner, sin contar como otro cambio: ni «Atrás» ni «Deshacer» paran entre medias. */
  rectificar: (filtros: Filtros) => void;
  /** Enseña unos filtros sin aplicarlos todavía; `null` vuelve a los de la URL. */
  probar: (filtros: Filtros | null) => void;
  /** Sin nada que deshacer (o rehacer), `null`. */
  deshacer: (() => void) | null;
  rehacer: (() => void) | null;
  /** La hoja de filtros del móvil. */
  hoja: { abierta: boolean; abrir: () => void; cerrar: () => void };
  /** El texto buscado que se ha devuelto al campo para corregirlo, y cuántas veces. */
  retomado: { texto: string; vez: number };
  retomarTexto: (texto: string) => void;
  emergente: Emergente | null;
  /** Abre junto a `ancla`; si ya estaba abierto ahí, lo cierra. */
  abrir: (ancla: HTMLElement, contenido: Contenido) => void;
  cerrar: () => void;
}

const PARSERS = Object.fromEntries(PARAMETROS.map((p) => [p, parseAsString]));
/** Lo que se deshace: la vista y las columnas que se recordaban entonces. */
interface Paso {
  vista: Params;
  suyas: ColumnasRecordadas;
}
const PASOS = 40;
/** Varios filtros seguidos son un solo paso del historial: «Atrás» no los desanda de uno en uno. */
const SEGUIDOS_MS = 800;

const mayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

function useRotulo({ gruposCpv, faltan }: EnPlazo): RotuloValor {
  const { data: meta } = useMetaFilters();
  return useCallback(
    (d, valor) => {
      const { sinDato, rotulo } = DIMENSION[d];
      // Lo que no se ha podido cargar no es que no esté: «Sin pliego leído» sería inventárselo.
      if (valor === SIN_DATO) return faltan.includes(d) ? SIN_CIFRA : mayuscula(sinDato);
      return rotulo?.(valor, { meta, gruposCpv }) ?? valor;
    },
    [meta, gruposCpv, faltan],
  );
}

const mismos = (a: Params, b: Params) => JSON.stringify(a) === JSON.stringify(b);
const otrosFiltros = (a: Params, b: Params) => [...PARAMETROS_FILTROS, "plazo"].some((p) => a[p] !== b[p]);

/** Ctrl+Z y Ctrl+Mayús+Z, salvo mientras se escribe: ahí son del campo. */
function useTeclasDeshacer(deshacer: (() => void) | null, rehacer: (() => void) | null) {
  const alPulsar = useEffectEvent((event: KeyboardEvent) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || event.key.toLowerCase() !== "z") return;
    if (event.target instanceof Element && event.target.closest("input, textarea, [contenteditable=true]")) return;
    event.preventDefault();
    (event.shiftKey ? rehacer : deshacer)?.();
  });
  useEffect(() => {
    const escuchar = (event: KeyboardEvent) => alPulsar(event);
    window.addEventListener("keydown", escuchar);
    return () => window.removeEventListener("keydown", escuchar);
  }, []);
}

export function useMesa(): Mesa {
  const [hoy] = useState(() => diaNumero(diaISO())!);
  const [params, setParams] = useQueryStates(PARSERS, { history: "replace", shallow: true });
  const recordadas = useColumnasRecordadas();
  useLayoutEffect(cargarColumnas, []);
  const deLaUrl = useMemo(() => leerEstado((p) => params[p], recordadas), [params, recordadas]);
  const estado = useMemo(() => loQueAplica(deLaUrl), [deLaUrl]);
  const [prueba, probar] = useState<Filtros | null>(null);
  const [{ antes, despues }, setPasos] = useState<{ antes: readonly Paso[]; despues: readonly Paso[] }>({
    antes: [],
    despues: [],
  });
  const [emergente, setEmergente] = useState<Emergente | null>(null);
  const [retomado, setRetomado] = useState({ texto: "", vez: 0 });

  // Quien guarda `cambiar` para después (el «Deshacer» de un aviso) parte de lo que haya entonces.
  const alDia = useRef(deLaUrl);
  // Antes que los efectos de los componentes de dentro, que también cambian filtros.
  useLayoutEffect(() => {
    alDia.current = deLaUrl;
  }, [deLaUrl]);

  /** Cuándo se apuntó en el historial del navegador el último cambio de filtro. */
  const apuntado = useRef(-Infinity);
  const [hoja, setHoja] = useState(false);
  /** Lo último que se ha puesto: al volver con «Atrás», la URL puede haberse vaciado ya. */
  const puesto = useRef<Params>({});
  const ir = useCallback(
    (vista: Params, conFiltros: boolean) => {
      const destino = (puesto.current = sinRecordadas(vista, useColumnasRecordadas.getState()));
      const seguido = hoja || performance.now() - apuntado.current < SEGUIDOS_MS;
      if (conFiltros) apuntado.current = performance.now();
      void setParams(destino, { history: conFiltros && !seguido ? "push" : "replace" });
    },
    [setParams, hoja],
  );
  /** Las que han sido las propias en esta visita: «Atrás» trae las de antes, que no son las últimas. */
  const propias = useRef(new Set<string>());
  const sonPropias = useCallback((plazo: Plazo, cols: string | null) => {
    propias.current.add(`${plazo} ${useColumnasRecordadas.getState()[plazo] ?? null}`);
    return propias.current.has(`${plazo} ${cols}`);
  }, []);
  const cambiar = useCallback(
    (parcial: Partial<Estado>) => {
      probar(null);
      const nuevo = { ...alDia.current, ...parcial };
      const previo = escribirEstado(alDia.current);
      const siguiente = escribirEstado(nuevo);
      if (mismos(previo, siguiente)) return;
      const { plazo } = alDia.current;
      const suyas = useColumnasRecordadas.getState();
      setPasos(({ antes }) => ({ antes: [...antes, { vista: previo, suyas }].slice(-PASOS), despues: [] }));
      // Solo las que se eligen partiendo de las propias: las de una vista guardada o un enlace son de ellos,
      // y retocarlas no borra las de uno.
      const partenDeLasPropias = sonPropias(plazo, previo.cols);
      if (parcial.columnas && siguiente.cols !== previo.cols) {
        // Con filtros es una vista, y las columnas que trae son de ella aunque antes fueran las propias.
        if (parcial.filtros) propias.current.delete(`${nuevo.plazo} ${siguiente.cols}`);
        else if (partenDeLasPropias) recordarColumnas(plazo, siguiente.cols);
      }
      ir(siguiente, parcial.filtros != null);
    },
    [ir, sonPropias],
  );
  const filtrar = useCallback(
    (filtros: Filtros, plazo?: Plazo) => {
      if (!plazo) return cambiar({ filtros });
      const { plazo: este } = alDia.current;
      const { cols } = escribirEstado(alDia.current);
      const suyas = useColumnasRecordadas.getState();
      const deEste = sonPropias(este, cols) ? { [este]: cols ?? undefined } : {};
      cambiar(conPlazo(alDia.current, plazo, hoy, filtros, { ...suyas, ...deEste }));
    },
    [cambiar, hoy, sonPropias],
  );
  const rectificar = useCallback((filtros: Filtros) => ir(escribirEstado({ ...alDia.current, filtros }), false), [ir]);

  // La hoja de filtros del móvil: «Atrás» la cierra, y lo que se filtra dentro es un solo paso del historial.
  const alAbrirHoja = useRef<Params>({});
  const abrirHoja = useCallback(() => {
    // Mientras se descarga, su botón sigue ahí: otro toque apuntaría otro paso.
    if (hoja) return;
    alAbrirHoja.current = puesto.current = escribirEstado(alDia.current);
    window.history.pushState(window.history.state, "");
    setHoja(true);
  }, [hoja]);
  const sinCambios = () => mismos(alAbrirHoja.current, puesto.current);
  const cerrarHoja = () => {
    setHoja(false);
    if (sinCambios()) window.history.back();
  };
  const alVolver = useEffectEvent(() => {
    apuntado.current = -Infinity;
    if (!hoja) return;
    setHoja(false);
    // Después del `popstate`: mientras lo atiende, `nuqs` descarta lo que se le pida escribir.
    if (!sinCambios()) setTimeout(() => void setParams(puesto.current, { history: "push" }));
  });
  useEffect(() => {
    const volver = () => alVolver();
    window.addEventListener("popstate", volver);
    return () => window.removeEventListener("popstate", volver);
  }, []);

  // «Atrás» ya ha podido volver a un paso: ese no cuenta como algo que deshacer.
  const actual = { vista: escribirEstado(deLaUrl), suyas: recordadas };
  const ultimo = antes.findLastIndex((paso) => !mismos(paso.vista, actual.vista));
  const proximo = despues.findIndex((paso) => !mismos(paso.vista, actual.vista));
  const volverA = ({ vista, suyas }: Paso) => {
    // Deshacer no se junta con lo que deshace: dejaría dos entradas iguales en el historial.
    apuntado.current = -Infinity;
    restaurarColumnas(suyas);
    ir(vista, otrosFiltros(vista, actual.vista));
  };
  const deshacer =
    ultimo < 0
      ? null
      : () => {
          setPasos({ antes: antes.slice(0, ultimo), despues: [actual, ...despues] });
          volverA(antes[ultimo]);
        };
  const rehacer =
    proximo < 0
      ? null
      : () => {
          setPasos({ antes: [...antes, actual], despues: despues.slice(proximo + 1) });
          volverA(despues[proximo]);
        };
  useTeclasDeshacer(deshacer, rehacer);
  const retomarTexto = useCallback((texto: string) => setRetomado(({ vez }) => ({ texto, vez: vez + 1 })), []);

  const abrir = useCallback((ancla: HTMLElement, contenido: Contenido) => {
    setEmergente((previo) => (previo?.ancla === ancla ? null : { ancla, contenido }));
  }, []);
  const cerrar = useCallback(() => setEmergente(null), []);

  const { plazo } = estado;
  const enPlazo = useEnPlazo(estado.filtros, plazo, hoy);
  const rotulo = useRotulo(enPlazo);
  const { faltan } = enPlazo;
  const sobrantes = useMemo(
    () => COLUMNAS.filter((c) => !aplica(c, plazo) && filtrada(estado.filtros, c)),
    [plazo, estado.filtros],
  );
  const filtros = useMemo(
    () => sinColumnas(prueba ?? estado.filtros, [...faltan, ...sobrantes]),
    [prueba, estado.filtros, faltan, sobrantes],
  );

  return {
    ...enPlazo,
    hoy,
    sobrantes,
    rotulo,
    estado,
    filtros,
    cambiar,
    filtrar,
    rectificar,
    probar,
    deshacer,
    rehacer,
    hoja: { abierta: hoja, abrir: abrirHoja, cerrar: cerrarHoja },
    retomado,
    retomarTexto,
    emergente,
    abrir,
    cerrar,
  };
}
