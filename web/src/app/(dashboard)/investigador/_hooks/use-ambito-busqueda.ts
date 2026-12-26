"use client";

/** El ámbito de la barra, como lo piden la búsqueda y el asistente, y en palabras. */

import { useMemo } from "react";
import type { FiltrosCorpus } from "@/lib/api-types";
import { useFilters } from "@/lib/filters";
import { formatDate } from "@/lib/utils";

// Una sola referencia: los efectos del asistente dependen de este objeto.
const SIN_AMBITO: FiltrosCorpus = {};

/**
 * Se mandan TODOS los valores (no solo el primero) y la búsqueda los aplica en
 * su propia consulta. El mismo objeto va a la lista y al asistente:
 * `FiltrosCorpus` lo ata a los dos contratos.
 */
export function useAmbitoBusqueda(aplicar: boolean): { ambito: string[]; filtros: FiltrosCorpus } {
  const { ccaas, tecnologias, rango } = useFilters();
  const ccaasClave = ccaas.join();
  const tecnologiasClave = tecnologias.join();
  const deLaBarra = useMemo<FiltrosCorpus>(() => {
    const extras: FiltrosCorpus = {};
    if (ccaas.length > 0) extras.ccaa = ccaas;
    if (tecnologias.length > 0) extras.tecnologia = tecnologias;
    if (rango.desde) extras.fecha_desde = rango.desde;
    if (rango.hasta) extras.fecha_hasta = rango.hasta;
    return extras;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- las listas entran por su clave estable
  }, [ccaasClave, tecnologiasClave, rango.desde, rango.hasta]);

  // Los mismos filtros, a la vista: también cuando no se aplican, porque la
  // barra de arriba los sigue enseñando puestos.
  const ambito = useMemo(() => {
    const chips = [...(deLaBarra.ccaa ?? []), ...(deLaBarra.tecnologia ?? [])];
    const { fecha_desde: desde, fecha_hasta: hasta } = deLaBarra;
    // Fechas en la forma de la casa («1 jul 2026»), no en ISO: el chip se lee.
    if (desde || hasta) chips.push(`${desde ? formatDate(desde) : "…"} → ${hasta ? formatDate(hasta) : "…"}`);
    return chips;
  }, [deLaBarra]);

  return { ambito, filtros: aplicar ? deLaBarra : SIN_AMBITO };
}
