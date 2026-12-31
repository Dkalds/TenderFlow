"use client";

import * as React from "react";
import { useSession } from "@/lib/auth";
import { getJSON, setJSON } from "@/lib/storage";

/** La lista de antes no decía de quién era: se borra y no pasa a ninguna cuenta. */
const CLAVE_SIN_CUENTA = "licsap_search_history";
const MAX = 10;

function leer(clave: string): string[] {
  const guardado = getJSON<unknown>(clave, []);
  return Array.isArray(guardado) ? guardado.filter((h): h is string => typeof h === "string") : [];
}

/**
 * Búsquedas recientes de la cuenta que tiene la sesión abierta. El navegador puede
 * ser compartido: sin saber de quién es la sesión no se lee ni se guarda nada.
 */
export function useSearchHistory() {
  const { user } = useSession();
  const clave = user ? `historial_buscador:${user.user_id}` : null;
  const [escrito, setEscrito] = React.useState<{ clave: string; terminos: string[] } | null>(null);
  const history = React.useMemo(() => {
    if (!clave) return [];
    return escrito?.clave === clave ? escrito.terminos : leer(clave);
  }, [clave, escrito]);

  React.useEffect(() => {
    try {
      localStorage.removeItem(CLAVE_SIN_CUENTA);
    } catch {
      // Sin almacenamiento (modo privado) tampoco hay lista que borrar.
    }
  }, []);

  const addToHistory = (term: string) => {
    const trimmed = term.trim();
    if (!clave || trimmed.length < 2) return;
    const terminos = [trimmed, ...history.filter((h) => h !== trimmed)].slice(0, MAX);
    setJSON(clave, terminos);
    setEscrito({ clave, terminos });
  };

  return { history, addToHistory };
}
