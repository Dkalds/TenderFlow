/*
 * Módulo propio y sin dependencias: lo importa el modelo de la tabla de
 * Detalle, que también corre en el prefetch de servidor (`detalle/_lib/prefetch.ts`).
 * Desde `lib/export.ts` arrastraba `lib/toast` y, con él, Sonner como referencia
 * de cliente en el First Load de /detalle.
 */

/** Lo que quita `quitar_no_xml` de `shared/export_safety.py`, el CSV de servidor. */
const NO_XML = /[^\t\n\r\x20-\x7e\x80-\ud7ff\ue000-\ufffd\u{10000}-\u{10ffff}]/gu;

/**
 * Lo que un cliente de hojas de cálculo evalúa como fórmula: `=`, `+`, `-` o
 * `@`, también de ancho completo, al empezar la celda o tras los blancos que
 * algunos motores recortan antes de decidirlo (mismas listas que
 * `_FORMULA_PREFIXES` y `_LEADING_IGNORABLES` de `shared/export_safety.py`), o
 * una celda que arranca por tabulador o retorno de carro.
 */
const PREFIJO_DE_FORMULA = /^(?:[ \t\r\n\u00a0\u200b]*[=+\-@\uff1d\uff0b\uff0d\uff20]|[\t\r])/;

/**
 * Deja un texto como literal en una hoja de cálculo: sin caracteres de control
 * y, si Excel lo ejecutaría al abrir el fichero (inyección CSV), con un
 * apóstrofo delante que lo vuelve texto. Los títulos y órganos son texto de
 * terceros, así que esto no es teórico.
 */
export function neutralizarFormula(text: string): string {
  // Los saltos de línea y de página de Word quedan en uno normal: quitarlos pegaría dos palabras.
  const limpio = text.replace(/[\v\f]/g, "\n").replace(NO_XML, "");
  return PREFIJO_DE_FORMULA.test(limpio) ? `'${limpio}` : limpio;
}
