/**
 * Lleva la vista a un panel y le da el foco.
 *
 * Desplaza solo el contenedor con scroll más cercano, y no con
 * `scrollIntoView`: ése desplaza también el documento cuando algo lo desborda
 * —los `<select>` ocultos que monta Radix lo hacen—, y la cabecera de la ficha
 * se salía de la pantalla. El contenedor se busca en cada llamada porque no es
 * el mismo en todos los anchos. Sin animación si el sistema pide movimiento
 * reducido: el salto es consecuencia de un clic, no una transición que ver.
 */

import { useCallback, useEffect, useRef } from "react";

/** Aire sobre el panel al llegar, el mismo que el relleno del contenedor. */
const MARGEN = 16;

function contenedorConScroll(elemento: HTMLElement): HTMLElement | null {
  for (let nodo = elemento.parentElement; nodo; nodo = nodo.parentElement) {
    const { overflowY } = getComputedStyle(nodo);
    if ((overflowY === "auto" || overflowY === "scroll") && nodo.scrollHeight > nodo.clientHeight) return nodo;
  }
  return null;
}

/** Si el elemento está entero dentro del alto visible de su contenedor. */
function estaALaVista(elemento: HTMLElement): boolean {
  const contenedor = contenedorConScroll(elemento);
  if (!contenedor) return true;
  const caja = elemento.getBoundingClientRect();
  const marco = contenedor.getBoundingClientRect();
  return caja.top >= marco.top && caja.bottom <= marco.bottom;
}

export function llevarA(donde: string | HTMLElement): void {
  const destino = typeof donde === "string" ? document.getElementById(donde) : donde;
  if (!destino) return;
  const contenedor = contenedorConScroll(destino);
  if (contenedor) {
    const reducido = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const desplazamiento = destino.getBoundingClientRect().top - contenedor.getBoundingClientRect().top;
    // Con una barra pegada arriba, el contenedor dice cuánto tapa (`scroll-pt-*`).
    const tapado = parseFloat(getComputedStyle(contenedor).scrollPaddingTop) || 0;
    contenedor.scrollTo({
      top: contenedor.scrollTop + desplazamiento - tapado - MARGEN,
      behavior: reducido ? "auto" : "smooth",
    });
  }
  destino.focus({ preventScroll: true });
}

/**
 * Hace `algo` con lo que diga `selector` en cuanto exista: el destino puede
 * llegar después, con el código de su pestaña. Pasados diez segundos se deja,
 * que la persona ya estará en otra cosa.
 */
export function cuandoEste(selector: string, algo: (elemento: HTMLElement) => void): void {
  const intentar = () => {
    const elemento = document.querySelector<HTMLElement>(selector);
    if (elemento) algo(elemento);
    return elemento != null;
  };
  // Al siguiente fotograma: lo que acaba de pedirse todavía no está pintado.
  requestAnimationFrame(() => {
    if (intentar()) return;
    const observador = new MutationObserver(() => intentar() && soltar());
    const plazo = setTimeout(() => soltar(), 10_000);
    const soltar = () => {
      observador.disconnect();
      clearTimeout(plazo);
    };
    observador.observe(document.body, { childList: true, subtree: true });
  });
}

/**
 * El salto a un perfil que se abre lejos de donde se pulsa, y la vuelta al
 * cerrarlo. Se llama en el clic y no en un efecto: así vale también con la fila
 * ya abierta y no salta con el perfil que se abre solo al cargar.
 *
 * - `alPerfil()`: desde una lista, siempre.
 * - `alPerfil({ siNoSeVe: true })`: desde un gráfico, solo si la cabecera no está
 *   a la vista, para poder seguir saltando de punto en punto.
 *
 * Al cerrar, el foco vuelve al control que lo abrió, si sigue en la página y el
 * foco se perdió con el perfil. Si está en otro sitio no se toca: escribir en un
 * buscador que deja la lista vacía también cierra el perfil.
 */
export function useSaltoAlPerfil(idCabecera: string, abierto: boolean) {
  const origen = useRef<HTMLElement | null>(null);

  // En un efecto porque el cierre va en una transición: antes de que el perfil
  // salga del DOM, la posición de la fila es otra.
  useEffect(() => {
    const control = origen.current;
    if (abierto || !control) return;
    origen.current = null;
    const activo = document.activeElement;
    if (!control.isConnected || (activo && activo !== document.body)) return;
    if (estaALaVista(control)) control.focus({ preventScroll: true });
    else llevarA(control);
  }, [abierto]);

  return useCallback(
    ({ siNoSeVe = false }: { siNoSeVe?: boolean } = {}) => {
      const activo = document.activeElement;
      origen.current = activo instanceof HTMLElement && activo !== document.body ? activo : null;
      // Tras el render: con el perfil cerrado, su cabecera todavía no existe.
      requestAnimationFrame(() => {
        const cabecera = document.getElementById(idCabecera);
        if (cabecera && !(siNoSeVe && estaALaVista(cabecera))) llevarA(cabecera);
      });
    },
    [idCabecera],
  );
}
