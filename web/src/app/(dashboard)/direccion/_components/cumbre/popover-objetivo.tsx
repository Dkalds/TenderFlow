"use client";

/** El popover del objetivo y su formulario. Lo carga `boton-objetivo.tsx` después de pintar. */
import * as React from "react";

import { type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { FormularioObjetivo } from "../formulario-objetivo";
import { DisparadorObjetivo } from "./boton-objetivo";

export interface PopoverObjetivoProps {
  organizationId: number;
  anio: number;
  actual: number | null;
  /** Otro rótulo: acompaña a cifras ya propuestas, o el año ya acabó. */
  texto?: string;
  /** El año ya acabó: se corrige el que tenía. */
  cerrado?: boolean;
}

export function PopoverObjetivo({
  organizationId,
  anio,
  actual,
  texto,
  cerrado,
  ...montaje
}: PopoverObjetivoProps & MontajeDiferido) {
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const [abierto, setAbierto] = React.useState(abiertoAlMontar);
  return (
    <Popover open={abierto} onOpenChange={setAbierto}>
      <PopoverTrigger asChild>
        <DisparadorObjetivo ref={disparador} actual={actual} texto={texto} />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-88 max-w-[calc(100vw-2rem)] p-4" aria-label={`Objetivo de ${anio}`}>
        <FormularioObjetivo
          organizationId={organizationId}
          anio={anio}
          actual={actual}
          cerrado={cerrado}
          onCerrar={() => setAbierto(false)}
        />
      </PopoverContent>
    </Popover>
  );
}
