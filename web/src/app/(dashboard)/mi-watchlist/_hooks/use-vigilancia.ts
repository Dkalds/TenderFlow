"use client";

import { useMemo, useState } from "react";
import { type Pursuit, useLicitacionesConPursuit } from "@/hooks/use-pursuits";
import { useWatchlistItems } from "@/hooks/use-watchlist-items";
import type { Haz } from "../_components/faro/faro-dibujo";
import { hazDeRegla, porMirar, reglasDelFaro, TOPE_HACES } from "../_lib/vigilancia";
import type { MiWatchlistState } from "./use-mi-watchlist";

/** Con ninguna regla se ofrece lo que quepa en el faro sin apretar; con pocas, una más; con cinco ya hay bastante. */
const cuantasSugerir = (reglas: number) => (reglas === 0 ? 4 : reglas < 5 ? 1 : 0);

const SIN_OPORTUNIDADES: ReadonlyMap<string, Pursuit["id"]> = new Map();

/** Qué regla se mira, qué licitación está sobre la mesa y qué espera por ti. */
export function useVigilancia({
  rules = [],
  sugeridas,
  combined = [],
  descartadas,
  matchesLoading,
}: Pick<MiWatchlistState, "rules" | "sugeridas" | "combined" | "descartadas" | "matchesLoading">) {
  const pursuits = useLicitacionesConPursuit();
  const guardadas = useWatchlistItems();
  const [foco, setFoco] = useState<number | null>(null);
  const [marcada, setMarcada] = useState<string>();

  // Si una de las dos falla, se da por vacía: sobra algo ya visto, no falta nada.
  const enJuego = pursuits.data ?? SIN_OPORTUNIDADES;
  const favoritos = useMemo(() => new Set(guardadas.data?.map((item) => item.id_externo)), [guardadas.data]);
  const nuevas = useMemo(() => porMirar(combined, enJuego, favoritos), [combined, enJuego, favoritos]);

  // Una regla recién borrada deja de estar en foco.
  const enFoco = rules.find((regla) => regla.id === foco) ?? null;
  const deLaRegla = <R extends { reglas: number[] }>(lista: R[]) =>
    enFoco ? lista.filter((r) => r.reglas.includes(enFoco.id)) : lista;
  const cola = deLaRegla(nuevas);
  const elegida = combined.find((r) => r.id_externo === marcada) ?? cola[0];

  const delFaro = reglasDelFaro(rules, nuevas);
  const ofrecidas = sugeridas.slice(0, Math.min(cuantasSugerir(rules.length), TOPE_HACES - delFaro.length));
  const idsNuevas = new Set(nuevas.map((r) => r.id_externo));
  const haces: Haz[] = [
    ...delFaro.map((regla) =>
      hazDeRegla(regla, {
        resultados: combined,
        nuevas: idsNuevas,
        foco: enFoco?.id ?? null,
        elegida: elegida?.id_externo,
      }),
    ),
    ...ofrecidas.map((_, i) => ({ id: `sugerida-${i}`, luz: "apagado" as const, puntos: [] })),
  ];

  return {
    /** Hasta saber qué trae cada regla y qué está ya en juego o guardado, «por mirar» sería un número falso. */
    cargando: matchesLoading || pursuits.isLoading || guardadas.isLoading,
    enJuego,
    nuevas,
    cola,
    visibles: deLaRegla(combined),
    /** Cuántas de lo que se mira ya se descartaron. */
    descartadas: deLaRegla(descartadas).length,
    enFoco,
    enfocar: (id: number | null) => {
      setFoco(id);
      setMarcada(undefined);
    },
    elegida,
    elegir: setMarcada,
    haces,
    delFaro,
    /** Las que no caben en el faro. */
    aparte: rules.filter((regla) => !delFaro.includes(regla)),
    ofrecidas,
  };
}

export type Vigilancia = ReturnType<typeof useVigilancia>;
