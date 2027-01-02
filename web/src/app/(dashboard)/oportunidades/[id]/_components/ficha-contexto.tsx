"use client";

import * as React from "react";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { MemoriaDibujo } from "@/hooks/use-valores-animados";
import type { SalidaConControl } from "../../_hooks/use-salida-fase";
import type { LugarPaso } from "../../_lib/salida-fase";
import type { Vista } from "../_lib/vistas";

/** Lo que se abre encima de la ficha, desde cualquier vista. */
export type Dialogo = "oferta" | "responsable" | "campos" | "cerrar" | "presentar" | "comite";

/** Lo que va plegado y sigue abierto al volver de otra vista. */
export type Fila = "tareas" | "entrega" | "documento";

export interface Ficha {
  pursuit: Pursuit;
  vista: Vista;
  /** Cambia de vista y lleva el foco: al bloque `ancla` o, sin él, a su pestaña. */
  irA: (vista: Vista, ancla?: string) => void;
  abrir: (dialogo: Dialogo) => void;
  /** Lleva a donde se completa un paso pendiente. */
  completar: (lugar: LugarPaso) => void;
  salida: SalidaConControl;
  abiertas: Readonly<Record<Fila, boolean>>;
  alternar: (fila: Fila, abierta: boolean) => void;
  /** La última forma del río, para que la vista siguiente arranque de ella. */
  rio: MemoriaDibujo;
}

const Contexto = React.createContext<Ficha | null>(null);

export const FichaProvider = Contexto.Provider;

export function useFicha(): Ficha {
  const ficha = React.useContext(Contexto);
  if (!ficha) throw new Error("useFicha se usa dentro de la ficha de una oportunidad");
  return ficha;
}
