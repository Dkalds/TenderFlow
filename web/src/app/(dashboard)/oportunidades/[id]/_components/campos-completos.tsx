"use client";

import { esTerminal, type Pursuit } from "@/hooks/use-pursuits";
import { decisionesPermitidas } from "../../_lib/flujo";
import { FilaPlegable } from "./fila-plegable";
import { EditorCompleto } from "./secciones-diferidas";

/** Ancla y foco de la ficha: los pasos del cierre llevan aquí. */
export const ANCLA_CAMPOS = "ficha-campos";

/**
 * «Editar todos los campos», plegado.
 *
 * El formulario entero repetía lo que los bloques de arriba ya editan
 * —decisión, motivo, responsable— y ocupaba el final de la pestaña con campos
 * de cierre desde «Identificada». Es el sitio de las correcciones, no el del
 * día a día, así que va plegado; y como el editor llega por `next/dynamic`, no
 * se descarga hasta que alguien lo abre. Lo abre también un paso de cierre
 * pendiente (`abierto` lo controla la ficha).
 */
export function CamposCompletos({
  pursuit,
  abierto,
  onAlternar,
}: {
  pursuit: Pursuit;
  abierto: boolean;
  onAlternar: (abierto: boolean) => void;
}) {
  return (
    <FilaPlegable
      id={ANCLA_CAMPOS}
      titulo="Editar todos los campos"
      pista={esTerminal(pursuit.status) ? "Responsable, decisión, oferta y cierre" : "Responsable, decisión y oferta"}
      abierta={abierto}
      onAlternar={onAlternar}
    >
      <EditorCompleto pursuit={pursuit} decisiones={decisionesPermitidas(pursuit)} />
    </FilaPlegable>
  );
}
