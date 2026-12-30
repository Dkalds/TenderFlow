"use client";

import * as React from "react";
import { type SingleParserBuilder, useQueryState } from "nuqs";

/**
 * Estado local que la URL recuerda para cuando se vuelva a la pantalla.
 *
 * La URL solo se lee al montar. Leerla en vivo haría que «atrás», al cerrar la
 * ficha, deshiciera lo que se cambió con ella abierta: la ficha apila una
 * entrada en el historial y la anterior guarda los valores de antes de abrirla.
 */
export function useEstadoRecordado<T extends string | boolean>(
  clave: string,
  parser: SingleParserBuilder<T> & { readonly defaultValue: T },
): [T, (valor: T) => void] {
  const [enUrl, setEnUrl] = useQueryState(clave, parser.withOptions({ history: "replace", shallow: true }));
  const [valor, setValor] = React.useState<T>(enUrl);
  React.useEffect(() => {
    if (valor !== enUrl) void setEnUrl(valor);
  }, [enUrl, setEnUrl, valor]);
  return [valor, setValor];
}
