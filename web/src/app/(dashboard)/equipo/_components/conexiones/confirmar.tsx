"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";

/** Lo que rompe la conexión pide un segundo paso, con el foco en no hacerlo. */
export function Confirmar({
  pregunta,
  boton,
  peligro,
  ocupado,
  onSi,
  onCancelar,
}: {
  pregunta: string;
  boton: string;
  peligro: boolean;
  ocupado: boolean;
  onSi: () => void;
  onCancelar: () => void;
}) {
  const cancelar = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => cancelar.current?.focus(), []);
  return (
    <div role="group" aria-label={pregunta} className="mt-3 space-y-3">
      <p className="font-medium text-pretty">{pregunta}</p>
      <div className="flex gap-2">
        <Button variant={peligro ? "destructive" : "default"} className="h-11 flex-1" disabled={ocupado} onClick={onSi}>
          {boton}
        </Button>
        <Button ref={cancelar} variant="outline" className="h-11 flex-1" disabled={ocupado} onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
    </div>
  );
}
