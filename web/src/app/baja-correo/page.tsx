/**
 * Adonde lleva el enlace de baja del pie de un correo: la API redirige aquí
 * (`GET /watchlist/rules/baja` y `GET /notifications/baja`) con los datos firmados
 * del enlace. Abrirla no cambia nada: la baja la hace el botón, con el `POST`.
 */

import { ConfirmarBaja } from "./_components/confirmar-baja";
import type { EnlaceDeBaja } from "./_hooks/use-baja-correo";

type Consulta = Record<string, string | string[] | undefined>;

/** Los datos del enlace, o `null` si llegó cortado. La firma la comprueba la API. */
function enlaceDe({ k, u, tipo, t }: Consulta): EnlaceDeBaja | null {
  if (typeof t !== "string") return null;
  if (typeof k === "string") return { de: "alertas", datos: { k, t } };
  if (typeof u === "string" && typeof tipo === "string") return { de: "tipo", datos: { u, tipo, t } };
  return null;
}

export default async function BajaCorreoPage({ searchParams }: { searchParams: Promise<Consulta> }) {
  return <ConfirmarBaja enlace={enlaceDe(await searchParams)} />;
}
