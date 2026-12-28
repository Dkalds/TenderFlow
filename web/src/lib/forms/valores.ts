/**
 * Piezas de esquema para los valores que da un `<input>`: siempre cadenas.
 *
 * Cada límite de aquí repite uno que el backend ya aplica (el `Field` de
 * Pydantic citado en cada esquema); validarlo en cliente solo adelanta el
 * mensaje, no inventa una regla nueva.
 */

import * as z from "zod/mini";

/**
 * Número de un campo de texto, aceptando la coma decimal española. Para
 * porcentajes, pesos y plazos; un importe en euros se lee con `importeDeTexto`.
 */
export function numeroDeTexto(valor: string): number | null {
  const normalizado = valor.trim().replace(",", ".");
  if (!normalizado) return null;
  const numero = Number(normalizado);
  return Number.isFinite(numero) ? numero : null;
}

/**
 * Importe en euros de un campo de texto, o `null` si no se entiende o es
 * negativo. «450.000» son cuatrocientos cincuenta mil: en grupos de tres, el
 * punto separa miles y no decimales.
 */
export function importeDeTexto(texto: string): number | null {
  const limpio = texto.trim().replace(/€$/, "").trim();
  const importe = numeroDeTexto(/^[1-9]\d{0,2}(\.\d{3})+(,\d+)?$/.test(limpio) ? limpio.replaceAll(".", "") : limpio);
  return importe != null && importe >= 0 ? importe : null;
}

/**
 * Un importe guardado como valor inicial de su campo. Con coma decimal: «450.125»
 * se releería como 450125 al guardar sin haberlo tocado.
 */
export function textoDeImporte(importe: number | null | undefined): string {
  return importe == null ? "" : String(importe).replace(".", ",");
}

/**
 * ¿El rango va del derecho? Con un extremo vacío, siempre. Vale para importes y
 * para días `AAAA-MM-DD`, que se ordenan como texto.
 */
export function rangoDelDerecho<T extends number | string>(minimo: T | null, maximo: T | null): boolean {
  return minimo == null || maximo == null || minimo <= maximo;
}

/** Correo obligatorio (`EmailStr` en el backend). */
export const correo = z.pipe(
  z.string().check(z.trim(), z.minLength(1, "Escribe un correo electrónico.")),
  z.email("Ese correo no parece válido."),
);

/** Texto libre opcional con el `max_length` del backend. */
export function textoOpcional(maximo: number) {
  return z.string().check(z.maxLength(maximo, `Máximo ${maximo} caracteres.`));
}

/** Importe opcional en euros: vacío o un número no negativo (`ge=0`). */
export const importeOpcional = z
  .string()
  .check(
    z.refine(
      (valor) => !valor.trim() || importeDeTexto(valor) != null,
      "Escribe un importe en euros: solo cifras, sin signo negativo.",
    ),
  );

/** Entero opcional dentro de `[minimo, maximo]`. */
export function enteroOpcional(minimo: number, maximo: number) {
  return z.string().check(
    z.refine((valor) => {
      if (!valor.trim()) return true;
      const numero = numeroDeTexto(valor);
      return numero != null && Number.isInteger(numero) && numero >= minimo && numero <= maximo;
    }, `Escribe un número entero entre ${minimo} y ${maximo}.`),
  );
}
