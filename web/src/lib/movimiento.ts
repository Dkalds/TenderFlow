/**
 * Lo que se mueve porque cambió la lista: las filas de debajo de una que se va y la tarjeta
 * que pasa a otra columna. Son `ref` y no envoltorios: quien pinta la lista no cambia, y la
 * escritura no espera a la animación.
 */

/** Lo último fue pulsar, con ratón o dedo. El teclado no anima, y lo arrastrado ya se ha visto llegar. */
let pulsado = false;
if (typeof window !== "undefined") {
  const anotar = (gesto: Event) => {
    pulsado = gesto.type === "pointerdown";
  };
  for (const gesto of ["pointerdown", "keydown", "dragstart"]) {
    window.addEventListener(gesto, anotar, { capture: true, passive: true });
  }
}

/** Si se puede mover: el bloque de `globals.css` para movimiento reducido no alcanza a `animate()`. */
export const puedeMoverse = (nodo: Element) =>
  "animate" in nodo && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Las curvas son los tokens de `globals.css`, que `animate()` no lee solo. */
export const curva = (nombre: "--ease-out" | "--ease-in-out") =>
  getComputedStyle(document.documentElement).getPropertyValue(nombre) || "ease";

let seVan = 0;

/** `ref` de una fila: cuando se va ella sola, las de debajo suben hasta su sitio en vez de caer bajo el puntero. */
export function filaQueSeCierra(nodo: HTMLElement | null) {
  if (!nodo) return;
  return () => {
    if (!pulsado || !puedeMoverse(nodo)) return;
    seVan += 1;
    if (seVan > 1) return;
    const siguiente = nodo.nextElementSibling;
    const antes = siguiente?.getBoundingClientRect().top ?? 0;
    // Tras el commit: aquí React todavía no ha quitado la fila.
    queueMicrotask(() => {
      // Si se van varias es otra lista (un filtro, otra pestaña), no una fila descartada.
      const sola = seVan === 1;
      seVan = 0;
      if (!sola || nodo.isConnected || !siguiente?.isConnected) return;
      const sube = antes - siguiente.getBoundingClientRect().top;
      if (sube <= 0) return;
      siguiente.animate([{ marginTop: `${sube}px`, offset: 0 }], { duration: 150, easing: curva("--ease-out") });
    });
  };
}

const sitios = new Map<string, { estado?: string; x: number; y: number }>();

/**
 * `ref` de una tarjeta con `id` y `data-estado`: al cambiar de estado se monta en otra columna,
 * y va hasta ella desde donde estaba.
 */
export function tarjetaQueViaja(nodo: HTMLElement | null) {
  if (!nodo) return;
  const antes = sitios.get(nodo.id);
  if (antes && antes.estado !== nodo.dataset.estado && pulsado && puedeMoverse(nodo)) {
    const { x, y } = nodo.getBoundingClientRect();
    nodo.animate(
      [
        { translate: `${antes.x - x}px ${antes.y - y}px`, zIndex: 1 },
        { translate: "0px 0px", zIndex: 1 },
      ],
      { duration: 200, easing: curva("--ease-in-out") },
    );
  }
  return () => {
    const { x, y } = nodo.getBoundingClientRect();
    sitios.set(nodo.id, { estado: nodo.dataset.estado, x, y });
    // Solo cuenta la que vuelve a montarse en el mismo commit.
    queueMicrotask(() => sitios.delete(nodo.id));
  };
}
