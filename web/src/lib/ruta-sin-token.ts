/**
 * La dirección sin el token del dossier compartido, que es su credencial y va en
 * la ruta, en la web y en la API. Misma regla que `observability/logging.py`.
 */
export function rutaSinToken(url: string): string {
  return url.replace(/(\/compartido\/)[^/?#\s"]+/g, "$1[token]");
}
