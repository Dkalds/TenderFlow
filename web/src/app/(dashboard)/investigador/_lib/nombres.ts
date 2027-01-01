/** Nombres para un rótulo o un titular, donde no cabe el oficial. Cerca va siempre el nombre entero. */

/** «, S.L.», «SAU», «S.L.P.», «, S.A. (Sociedad Unipersonal)». */
const FORMA_JURIDICA = /[\s,]+(?:S\.?\s?[AL]\.?(?:\s?[ULP]\.?)?|S\.?\s?COOP\.?)(?:\s*\(.*\))?\s*$/i;
const SIGLAS_FINALES = /\(([A-ZÁÉÍÓÚÑ]{2,12})\)\s*$/;
const MAX_ROTULO = 30;

/** Corta entre palabras, y lo dice. */
export function cortar(texto: string, max: number): string {
  if (texto.length <= max) return texto;
  const entero = texto.slice(0, max + 1).replace(/[\s,]+\S*$/, "");
  return `${entero.length > max ? texto.slice(0, max) : entero}…`;
}

/** «SISTEMAS INTEGRALES DE REDES, S.L. (SIRT)» es «SIRT»; «Informática El Corte Inglés, S.A.» pierde la forma jurídica. */
export function nombreCortoEmpresa(nombre: string): string {
  const siglas = SIGLAS_FINALES.exec(nombre)?.[1];
  const corto = siglas ?? nombre.replace(FORMA_JURIDICA, "").trim();
  return cortar(corto || nombre, MAX_ROTULO);
}

/** El nombre en dos líneas como mucho dentro de una burbuja, o nada si no cabe entero. */
export function enBurbuja(nombre: string, porLinea: number): string[] {
  const lineas: string[] = [];
  for (const palabra of nombre.split(" ")) {
    const ultima = lineas.at(-1);
    if (palabra.length > porLinea) return [];
    if (ultima !== undefined && `${ultima} ${palabra}`.length <= porLinea)
      lineas[lineas.length - 1] = `${ultima} ${palabra}`;
    else lineas.push(palabra);
  }
  return lineas.length <= 2 ? lineas : [];
}
