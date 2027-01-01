"use client";

import { useCallback, useMemo, useState } from "react";
import { parseAsString, useQueryStates } from "nuqs";
import { useMetaFilters } from "@/hooks/use-meta-filters";
import { estadoLabel } from "@/lib/estados";
import { resolverCodigo } from "@/lib/procedimientos";
import { nombreTecnologia } from "@/lib/tecnologias";
import { diaISO } from "@/lib/utils";
import { escribirEstado, leerEstado, PARAMETROS, type Estado, type Params } from "../_lib/en-plazo/estado";
import { diaNumero, SIN_DATO, sinColumna, type Columna, type Dimension, type Filtros } from "../_lib/en-plazo/filtros";
import type { RotuloValor } from "../_lib/en-plazo/orden";
import { NOMBRE_SIN_DATO } from "../_lib/en-plazo/titular";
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

/** Todo lo que comparten la banda, la cabecera, las filas y los menús de la lista en plazo. */
export interface Mesa extends EnPlazo {
  /** Hoy, en días desde 1970. */
  hoy: number;
  rotulo: RotuloValor;
  estado: Estado;
  /** Los que se ven aplicados: los de la URL o, al arrastrar, los que quedarían. Sin Score calculado, sin el suyo. */
  filtros: Filtros;
  /** Cambia algo de la vista. Se puede deshacer. */
  cambiar: (parcial: Partial<Estado>) => void;
  filtrar: (filtros: Filtros) => void;
  /** Enseña unos filtros sin aplicarlos todavía; `null` vuelve a los de la URL. */
  probar: (filtros: Filtros | null) => void;
  /** Sin nada que deshacer (o rehacer), `null`. */
  deshacer: (() => void) | null;
  rehacer: (() => void) | null;
  emergente: Emergente | null;
  /** Abre junto a `ancla`; si ya estaba abierto ahí, lo cierra. */
  abrir: (ancla: HTMLElement, contenido: Contenido) => void;
  cerrar: () => void;
}

const PARSERS = Object.fromEntries(PARAMETROS.map((p) => [p, parseAsString]));
const PASOS = 40;

const mayuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

function useRotulo(): RotuloValor {
  const { data: meta } = useMetaFilters();
  return useCallback(
    (d, valor) => {
      if (valor === SIN_DATO) return mayuscula(NOMBRE_SIN_DATO[d]);
      if (d === "tecnologia") return nombreTecnologia(valor);
      if (d === "estado") return estadoLabel(valor);
      if (d === "procedimiento" || d === "tipo") {
        return resolverCodigo(meta, d === "tipo" ? "tipo_contrato" : d, valor)?.etiqueta ?? valor;
      }
      return valor;
    },
    [meta],
  );
}

export function useMesa(): Mesa {
  const [hoy] = useState(() => diaNumero(diaISO())!);
  const rotulo = useRotulo();
  const [params, setParams] = useQueryStates(PARSERS, { history: "replace", shallow: true });
  const estado = useMemo(() => leerEstado((p) => params[p]), [params]);
  const [prueba, probar] = useState<Filtros | null>(null);
  const [{ antes, despues }, setPasos] = useState<{ antes: readonly Params[]; despues: readonly Params[] }>({
    antes: [],
    despues: [],
  });
  const [emergente, setEmergente] = useState<Emergente | null>(null);

  const cambiar = useCallback(
    (parcial: Partial<Estado>) => {
      probar(null);
      const previo = escribirEstado(estado);
      const siguiente = escribirEstado({ ...estado, ...parcial });
      if (JSON.stringify(previo) === JSON.stringify(siguiente)) return;
      setPasos((pasos) => ({ antes: [...pasos.antes, previo].slice(-PASOS), despues: [] }));
      void setParams(siguiente);
    },
    [estado, setParams],
  );
  const filtrar = useCallback((filtros: Filtros) => cambiar({ filtros }), [cambiar]);

  const deshacer = () => {
    setPasos({ antes: antes.slice(0, -1), despues: [escribirEstado(estado), ...despues] });
    void setParams(antes.at(-1)!);
  };
  const rehacer = () => {
    setPasos({ antes: [...antes, escribirEstado(estado)], despues: despues.slice(1) });
    void setParams(despues[0]);
  };

  const abrir = useCallback((ancla: HTMLElement, contenido: Contenido) => {
    setEmergente((previo) => (previo?.ancla === ancla ? null : { ancla, contenido }));
  }, []);
  const cerrar = useCallback(() => setEmergente(null), []);

  const enPlazo = useEnPlazo(estado.filtros);
  const sinScore = enPlazo.volverAPuntuar != null;
  const filtros = useMemo(() => {
    const puestos = prueba ?? estado.filtros;
    // Sin Score calculado no se sabe cuáles lo cumplen: dejar la lista a cero sería decir que ninguna.
    return sinScore ? sinColumna(puestos, "score") : puestos;
  }, [prueba, estado.filtros, sinScore]);

  return {
    ...enPlazo,
    hoy,
    rotulo,
    estado,
    filtros,
    cambiar,
    filtrar,
    probar,
    deshacer: antes.length ? deshacer : null,
    rehacer: despues.length ? rehacer : null,
    emergente,
    abrir,
    cerrar,
  };
}
