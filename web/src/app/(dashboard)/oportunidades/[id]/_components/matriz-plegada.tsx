"use client";

import * as React from "react";
import dynamic from "next/dynamic";
import { PanelLoading } from "@/components/console/panel";
import type { Pursuit } from "@/hooks/use-pursuits";
import { FilaPlegable } from "./fila-plegable";

// Plegada, no hace falta en el First Load de la ficha: llega al abrirla.
const MatrizGoNoGo = dynamic(() => import("./matriz-go-no-go").then((modulo) => modulo.MatrizGoNoGo), {
  loading: () => <PanelLoading height={220} />,
});

/**
 * La matriz ponderada, plegada y secundaria (D54, plan 2026-10).
 *
 * En producción no tenía ni una puntuación: la oportunidad se decide con el
 * checklist, que contrasta el pliego con la capacidad de la organización sin
 * pedir nada a mano. La matriz sigue —quien pondera criterios propios la
 * usa—, pero ya no se pone entre el usuario y la decisión: va al final,
 * cerrada, y ni se descarga ni se pide hasta que alguien la abre. Si a los 30 días de
 * medir sigue sin uso, se retira (R2).
 */
export function MatrizPlegada({ pursuit }: { pursuit: Pursuit }) {
  const [abierta, setAbierta] = React.useState(false);

  return (
    <FilaPlegable
      titulo="Matriz ponderada"
      pista="Opcional: puntúa cinco criterios de 1 a 5 con los pesos de tu organización"
      abierta={abierta}
      onAlternar={setAbierta}
    >
      <MatrizGoNoGo pursuit={pursuit} />
    </FilaPlegable>
  );
}
