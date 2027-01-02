/** El foco, a la licitación del cursor: a su fila o, en el móvil, al título que abre su tarjeta. */
export function enfocarCursor(opciones?: FocusOptions) {
  const fila = document.querySelector<HTMLElement>('[data-detalle-row="cursor"]');
  (fila?.matches("[tabindex]") ? fila : fila?.querySelector<HTMLElement>("h2 a, h3 a"))?.focus(opciones);
}
