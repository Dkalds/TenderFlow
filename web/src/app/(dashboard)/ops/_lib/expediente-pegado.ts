/**
 * El identificador que hay en lo pegado: el propio identificador, el `?lic=` o
 * `?ver=` de un enlace de la app, o la referencia con la que acaba el de una ficha
 * pública, que la API sabe leer.
 */
export function idDeLoPegado(texto: string): string {
  const pegado = texto.trim();
  // Un `placsp:123:EXP` también es una URL válida para `new URL`.
  if (!/^https?:\/\//i.test(pegado) || !URL.canParse(pegado)) return pegado;
  const { searchParams, pathname } = new URL(pegado);
  return searchParams.get("lic") ?? searchParams.get("ver") ?? pathname.split("/").filter(Boolean).at(-1) ?? pegado;
}
