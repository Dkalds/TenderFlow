"use client";

import { cambioDeDecision, DecidirGoNoGo, type Decision } from "@/components/pursuits/decidir-go-no-go";
import type { UpdatePursuitInput } from "@/hooks/use-pursuits";

interface Props {
  version: number;
  guardando: boolean;
  onGuardar: (cambio: UpdatePursuitInput, alGuardar: () => void) => void;
}

const comunes = ({ version, guardando, onGuardar }: Props) => ({
  guardando,
  onGuardar: (tomada: Decision, alGuardar: () => void) => onGuardar(cambioDeDecision(tomada, version), alGuardar),
  // La talla de los demás botones de la ficha: el suyo es el de una fila.
  className: "h-9 px-4 text-tf-body md:h-9",
  align: "start" as const,
});

/** La decisión antes de llegar a su fase. Va aparte para que su popover no cargue con la ficha. */
export function DecidirYa(props: Props) {
  return <DecidirGoNoGo etiqueta="Decidir ya" variant="outline" {...comunes(props)} />;
}

/** La decisión en su fase: cada botón ya dice cuál es y solo pregunta el motivo. */
export function GoYNoGo(props: Props) {
  return (
    <>
      <DecidirGoNoGo etiqueta="Go" fija="go" variant="default" {...comunes(props)} />
      <DecidirGoNoGo etiqueta="No-Go" fija="no_go" variant="outline" {...comunes(props)} />
    </>
  );
}
