"use client";

import * as React from "react";

/** Lo que se está ensayando sobre lo guardado, hasta que se guarda o se descarta. */
export interface Borrador<T> {
  valor: T | undefined;
  cambiar: (nuevo: T) => void;
  sucio: boolean;
  /** Con lo que se envió, solo si sigue siendo eso: lo tocado mientras se guardaba no se pierde. */
  descartar: (enviado?: T) => void;
}

export function useBorrador<T>(guardado: T | undefined): Borrador<T> {
  const [editado, setEditado] = React.useState<{ valor: T } | null>(null);
  return {
    valor: editado ? editado.valor : guardado,
    cambiar: (valor) => setEditado({ valor }),
    sucio: editado !== null && JSON.stringify(editado.valor) !== JSON.stringify(guardado),
    descartar: (enviado) => setEditado((ahora) => (enviado !== undefined && ahora?.valor !== enviado ? ahora : null)),
  };
}
