/**
 * Cabeceras con las que el servidor de Next se identifica ante la API (opción B
 * del RFC 2026-10-24).
 *
 * El rate-limit de la API es por IP y estas peticiones salen de la de egreso de
 * Vercel. Con el secreto, la API sabe que son de la web y se cree la IP que mandan.
 *
 * Es una variable **de servidor** (`API_ORIGIN_SECRET`, nunca `NEXT_PUBLIC_*`):
 * Next no la inyecta en el bundle del navegador. Sin ella no se manda nada.
 *
 * El `fetch` que las lleva va con `redirect: "error"`: el secreto solo va a la API.
 */

/**
 * La misma que pone `web/vercel.json` al reenviar `/api/*` y que verifica
 * `api/middleware.py::_trusted_client_ip`.
 */
export const CABECERA_SECRETO_ORIGEN = "x-tf-origin-secret"; // pragma: allowlist secret -- nombre de cabecera

/**
 * El secreto y, si detrás hay un visitante (`entrantes`, las cabeceras de su
 * petición), el `x-real-ip` que puso Vercel: la API cuenta por él. En build e ISR
 * no lo hay.
 */
export function cabecerasDeOrigen(entrantes?: Pick<Headers, "get">): Record<string, string> {
  const secreto = process.env.API_ORIGIN_SECRET;
  if (!secreto) return {};
  const ipVisitante = entrantes?.get("x-real-ip");
  return { [CABECERA_SECRETO_ORIGEN]: secreto, ...(ipVisitante && { "x-real-ip": ipVisitante }) };
}
