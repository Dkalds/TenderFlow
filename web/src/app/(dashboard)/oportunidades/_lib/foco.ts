/**
 * Dónde se sigue tras mover o decidir, que quita el botón pulsado. En el tablero, su tarjeta o,
 * si salió de él, las cerradas (su botón va detrás de todas: solo sale si la tarjeta no está).
 * Con una sola fase a la vista no hay ese botón: la fase en la que se estaba.
 * En la ficha, lo primero que se puede hacer ahora.
 */
export const dondeSigue = (id: number | string) =>
  document.querySelector<HTMLElement>(`#oportunidad-${id} a,#boton-cerrada,#ficha-acciones :is(a,:enabled)`) ??
  document.querySelector<HTMLElement>("#ficha-acciones,[id^=fase-] [aria-expanded=true],[id^=fase-][tabindex]");

/** Lleva ahí el foco cuando la pantalla ya ha cambiado, si se había quedado sin sitio. */
export function seguirConElFoco(id: number | string) {
  setTimeout(() => {
    if (document.activeElement === document.body) dondeSigue(id)?.focus();
  });
}
