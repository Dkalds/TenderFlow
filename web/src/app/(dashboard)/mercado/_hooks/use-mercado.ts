"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { useHidratado } from "@/hooks/use-hidratado";
import { fetchWithAuth, type ApiGetResult } from "@/lib/api-client";
import { EMPTY_SCOPE } from "@/lib/filters";
import { META_ERROR_EN_LINEA } from "@/lib/query-feedback";
import { mercadoKeys } from "@/lib/query-keys";
import { getJSON, remove, setJSON } from "@/lib/storage";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";
import type { Ambito, Mercado } from "../_lib/cifras";

const RUTA = "/api/v1/analytics/mercado";

/** El mercado entero, de una vez: cambiar de tecnología o de pestaña no pide nada más. */
export function useMercado() {
  return useQuery({
    queryKey: mercadoKeys.anual,
    queryFn: ({ signal }) => fetchWithAuth<ApiGetResult<typeof RUTA>>(RUTA, { signal }),
    // Cambia con cada ingesta, no mientras se mira.
    staleTime: 15 * 60 * 1000,
    meta: META_ERROR_EN_LINEA,
  });
}

export const TODO = "TODO";
const RECUERDO = "mercado:tecnologia";

/**
 * Los filtros de la app que llegan en la URL y aquí no cuentan: todos menos la tecnología,
 * si es una de las que se pueden mirar, y la comunidad donde se puede elegir.
 */
export function useFiltrosSinUso(eligeComunidad = false) {
  const params = useSearchParams();
  // Lo ya cargado: con `useMercado`, montar la pantalla de fallo volvería a pedirlo sin fin.
  const ambitos = useQueryClient().getQueryData<Mercado>(mercadoKeys.anual)?.ambitos;
  const cuenta: Record<string, boolean | undefined> = {
    tecnologia: ambitos?.some((a) => a.codigo === params.get("tecnologia") && a.grupo !== "cpv"),
    ccaa: eligeComunidad && ambitos?.[0].comunidades?.some((c) => c.ccaa === params.get("ccaa")),
  };
  const claves = Object.keys(EMPTY_SCOPE).filter((k) => params.get(k) && !cuenta[k]);
  return {
    cuantos: ambitos ? claves.length : 0,
    quitar: () => {
      const query = queryActual();
      claves.forEach((clave) => query.delete(clave));
      // Sin la de la URL mandaría la recordada, y se está mirando toda la tecnología.
      if (claves.includes("tecnologia")) remove(RECUERDO);
      reemplazarQuery(query);
    },
  };
}

/**
 * Qué tecnología se mira: la de la URL y, si no trae, la última que se eligió aquí.
 *
 * La recordada no se escribe en la URL: `tecnologia` es un filtro de toda la app y, al
 * salir de Mercado, acotaría pantallas que nadie ha acotado. Se escribe al elegirla.
 */
export function useTecnologia(ambitos: readonly Ambito[] | undefined) {
  const pedida = useSearchParams().get("tecnologia");
  const hidratado = useHidratado();
  const [elegida, setElegida] = useState<string>();
  const codigo = pedida ?? elegida ?? (hidratado ? getJSON(RECUERDO, TODO) : TODO);
  const ambito = ambitos?.find((a) => a.codigo === codigo && a.grupo !== "cpv") ?? ambitos?.[0];

  const elegir = (siguiente: string) => {
    const query = queryActual();
    if (siguiente === TODO) {
      query.delete("tecnologia");
      remove(RECUERDO);
    } else {
      query.set("tecnologia", siguiente);
      setJSON(RECUERDO, siguiente);
    }
    setElegida(siguiente);
    reemplazarQuery(query);
  };

  return { ambito, elegir };
}
