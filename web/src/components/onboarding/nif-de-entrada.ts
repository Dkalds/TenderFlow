/**
 * El NIF que se escribe en el Resumen y se busca en Equipo › Empresa. Pasa de una
 * pantalla a otra en memoria: ni en la dirección, que se comparte y queda en los
 * registros, ni en el almacenamiento del navegador.
 */
import { esNifValido } from "@/lib/legal-placeholder";

/** El NIF como lo guarda el servidor, o `null` si no puede ser uno. */
export function nifLimpio(texto: string): string | null {
  const nif = texto
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .replace(/^ES(?=.{9}$)/, "");
  return esNifValido(nif) ? nif : null;
}

/** Lo que se contesta al escribir uno que no puede ser. */
export const NIF_NO_CUADRA = "Ese NIF no cuadra. Revisa que esté entero.";

let dejado: string | null = null;

export const dejarNif = (nif: string): void => void (dejado = nif);
export const nifDejado = (): string | null => dejado;
export const olvidarNif = (): void => void (dejado = null);
