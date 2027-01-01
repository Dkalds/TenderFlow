"use client";

/**
 * Lo que pide Competidores y lo que se ha elegido mirar: la pregunta, la medida, la
 * tecnología, el periodo, la empresa del resumen y con quién se compara.
 *
 * La tecnología y el periodo son de la pantalla, no del ámbito: se mira un trozo y se
 * vuelve sin cambiar lo que ven las demás. Con fechas en el ámbito mandan esas. Van en la
 * URL (`?enfoque=`, `?periodo=`) para encontrarlas puestas al volver del análisis.
 */

import { useCallback, useMemo, useState } from "react";
import { parseAsString, useQueryState } from "nuqs";

import { useFilteredQuery } from "@/hooks/use-filtered-query";
import { useHidratado } from "@/hooks/use-hidratado";
import { useActiveOrganizationId } from "@/hooks/use-organization";
import { useOrganizationSettings } from "@/hooks/use-organization-settings";
import { useFilterParams, useFilters } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { nombreCortoTecnologia } from "@/lib/tecnologias";

import { empresasDe, type Modo, respuestas } from "../_lib/preguntas";
import { TODO_EL_MERCADO } from "../_lib/resumen-empresa";
import { type ClaveTramo, diaCorto, esTramo, type Tramo, TRAMO_INICIAL, tramoDe } from "../_lib/tramo";
import type { Metrica } from "./competidores-types";
import { useMovimientosVigiladas } from "./use-vigilados";
import { idsVigiladas } from "./vigilados";

/** La opción de tecnología que, como `TODO_EL_MERCADO`, no es una tecnología. */
const LO_PROPIO = "";
const SIN_TECNOLOGIAS: readonly string[] = [];

/** Los filtros del ámbito que aplica `/analytics/competitors`. */
const ACOTAN = ["tecnologia", "ccaa", "estado", "importe_min", "fecha_desde", "fecha_hasta"];

/**
 * Entre qué tecnologías se puede elegir y qué se pide con la elegida. Sin tecnología en
 * el ámbito, la competencia es la de lo que vende la organización.
 */
export function enfoque(foco: string, delAmbito: readonly string[], propias: readonly string[]) {
  const sueltas = (codigos: readonly string[]) =>
    codigos.length > 1 ? codigos.map((value) => ({ value, label: nombreCortoTecnologia(value) })) : [];
  const opciones = delAmbito.length
    ? delAmbito.length > 1
      ? [{ value: LO_PROPIO, label: "Todo" }, ...sueltas(delAmbito)]
      : []
    : propias.length
      ? [
          { value: LO_PROPIO, label: propias.length > 1 ? "Lo que vendes" : nombreCortoTecnologia(propias[0]) },
          ...sueltas(propias),
          { value: TODO_EL_MERCADO, label: "Todo el mercado" },
        ]
      : [];
  // Cambiar el ámbito puede dejar fuera lo que estaba elegido.
  const elegido = opciones.some((o) => o.value === foco) ? foco : LO_PROPIO;
  const base = delAmbito.length ? delAmbito : propias;
  const tecnologias = elegido === TODO_EL_MERCADO ? SIN_TECNOLOGIAS : elegido === LO_PROPIO ? base : [elegido];
  return { opciones, elegido, tecnologias };
}

export function useCompetencia() {
  const ambito = useFilterParams();
  const { rango, tecnologias: delAmbito } = useFilters();
  const organizacion = useActiveOrganizationId();
  const ajustes = useOrganizationSettings(organizacion);
  const hidratado = useHidratado();
  const listo = hidratado && (delAmbito.length > 0 || organizacion === null || !ajustes.isPending);

  const [foco, setFoco] = useQueryState("enfoque", parseAsString.withDefault(LO_PROPIO));
  const [pedido, setPedido] = useQueryState("periodo");
  const clave = esTramo(pedido) ? pedido : TRAMO_INICIAL;
  const [medida, setMetrica] = useState<Metrica>("importe");
  const [modo, setModo] = useState<Modo>("manda");
  const [pulsada, setPulsada] = useState<string | null>(null);
  const [comparada, setComparada] = useState<string | null>(null);
  const [eligiendo, setEligiendo] = useState(false);

  const casa = hidratado ? ajustes.data : undefined;
  // Las fichas de tu organización; `null` mientras no se sabe.
  const tuyas = useMemo(() => (casa?.empresas_propias ? new Set(casa.empresas_propias) : null), [casa]);
  const propias = casa?.tecnologias ?? SIN_TECNOLOGIAS;
  const { opciones, elegido, tecnologias } = enfoque(foco, delAmbito, propias);
  const acotado = tecnologias.length > 0 || ACOTAN.some((param) => param !== "tecnologia" && ambito[param]);
  const tramoPedido = tramoDe(clave, { delAmbito: rango, acotado });
  const propios: Record<string, string> = { ...tramoPedido.params };
  if (tecnologias.length) propios.tecnologia = tecnologias.join(",");

  const consulta = useFilteredQuery(
    ["analytics", "competitors"],
    "/api/v1/analytics/competitors",
    // El error lo pinta la vista en línea (PanelError): sin toast además.
    { enabled: listo, staleTime: 5 * 60 * 1000, meta: META_ERROR_EN_LINEA },
    { limit: "500", orden: "importe" },
    false,
    propios,
  );
  const data = consulta.data;
  // Con más contratos de los que se analizan, las cifras no son las del tramo entero.
  const desde = data?.truncado && data.primera_fecha ? diaCorto(data.primera_fecha) : null;
  const tramo: Tramo = desde
    ? { ...tramoPedido, en: `desde el ${desde}`, columnas: [`Desde el ${desde}`, tramoPedido.columnas[1]] }
    : tramoPedido;

  const movimientos = useMovimientosVigiladas().data;
  const vigiladas = useMemo(() => idsVigiladas(movimientos), [movimientos]);

  // Con contratos que no publican su importe solo se puede medir por cuántos son.
  const conImportes = !data || data.importe_total > 0;
  const metrica = conImportes ? medida : "count";
  // Dos órdenes y no uno: el mapa de contratos parte de los sitios del de importe.
  const porImporte = useMemo(() => empresasDe(data, conImportes ? "importe" : "count"), [data, conImportes]);
  const empresas = useMemo(
    () => (metrica === "importe" ? porImporte : empresasDe(data, "count")),
    [data, metrica, porImporte],
  );
  const tecnologia = tecnologias.length === 1 ? nombreCortoTecnologia(tecnologias[0]) : null;
  const dice = data ? respuestas(data, empresas, metrica, { tecnologia, ...tramo }) : null;

  const elegida = empresas.find((e) => e.nombre === pulsada) ?? empresas[0];
  const rival = empresas.find((e) => e.nombre === comparada && e !== elegida);

  const nombreElegida = elegida?.nombre;
  const pulsar = useCallback(
    (nombre: string) => {
      setEligiendo(false);
      if (eligiendo && nombre !== nombreElegida) {
        // Sin fijarla, un cambio de medida podría poner a otra en su sitio.
        setPulsada(nombreElegida ?? null);
        setComparada(nombre);
      } else {
        setPulsada(nombre);
        setComparada(null);
      }
    },
    [eligiendo, nombreElegida],
  );

  return {
    data,
    /** Lo que se ve es de la elección anterior. */
    desfasado: consulta.isPlaceholderData,
    error: data ? null : consulta.error,
    refetch: () => void consulta.refetch(),

    tecnologias: { opciones, elegida: elegido, elegir: (valor: string) => void setFoco(valor) },
    tramo,
    /** El periodo no se elige aquí si lo fija el ámbito o si se mira el mercado entero. */
    clave: acotado && !rango.desde && !rango.hasta ? clave : null,
    setClave: (valor: ClaveTramo) => void setPedido(valor === TRAMO_INICIAL ? null : valor),
    /** Para pedir o exportar lo mismo que se ve. */
    propios,
    /** La tecnología que se mira, si no es la del ámbito. */
    enfoque:
      elegido === TODO_EL_MERCADO
        ? TODO_EL_MERCADO
        : tecnologias.length && tecnologias.join() !== delAmbito.join()
          ? propios.tecnologia
          : null,

    conImportes,
    metrica,
    setMetrica,
    modo,
    setModo,
    empresas,
    porImporte,
    dice,

    elegida,
    rival,
    eligiendo,
    setEligiendo,
    pulsar,
    /** La de la comparación pasa a ser la del resumen. */
    verRival: () => rival && pulsar(rival.nombre),
    dejarDeComparar: () => setComparada(null),

    vigiladas,
    movimientos,
    tuyas,
    sinNifPropio: casa?.sin_nif_propio ?? false,
  };
}

export type Competencia = ReturnType<typeof useCompetencia>;
