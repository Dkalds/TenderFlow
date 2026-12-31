/**
 * Las direcciones de «Órganos». El nombre va en la query y no en la ruta: hay órganos
 * con una barra en el suyo.
 */
export const hrefFichaOrgano = (organo: string) => `/organos/ficha?organo=${encodeURIComponent(organo)}`;

/** La ficha de un cliente que el equipo sigue, con todos sus órganos. */
export const hrefFichaCuenta = (cuentaId: number) => `/organos/ficha?cuenta=${cuentaId}`;

/** La lista completa con esa búsqueda, para un nombre que no es el de ningún órgano. */
export const hrefBuscarOrgano = (texto: string) => `/organos?vista=todos&organo_q=${encodeURIComponent(texto)}`;

const INSTITUCION =
  /\b(?:ayuntamiento|diputaci[oó]n|universidad|universitat|cabildo|consell|mancomunidad|consorcio|hospital)\b.*/i;
const SIGLAS = /\b\p{Lu}{3,}\b/u;
/** «Aena. Dirección de Contratación». */
const ANTES_DEL_PUNTO = /^\p{L}{3,}(?=\. )/u;

/**
 * Con qué se buscan los demás órganos de un cliente: el nombre que le puso el equipo o,
 * si sigue con el del órgano, la institución o las siglas que lleva dentro. Vacío cuando
 * el nombre no da ninguna pista («Consejo de Administración»).
 */
export function terminoDelCliente({ nombre, organo_nombre }: { nombre: string; organo_nombre: string }): string {
  if (nombre !== organo_nombre) return nombre;
  const institucion = (INSTITUCION.exec(nombre) ?? ANTES_DEL_PUNTO.exec(nombre))?.[0];
  if (institucion) return institucion;
  // Todo en mayúsculas, cualquier palabra pasaría por siglas.
  return nombre === nombre.toUpperCase() ? "" : (SIGLAS.exec(nombre)?.[0] ?? "");
}
