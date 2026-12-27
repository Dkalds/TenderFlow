/**
 * La mecánica del tooltip de `tooltip.tsx` que no es React de pantalla: el
 * retardo compartido del grupo, dónde se coloca el contenido y qué lo descarta.
 */
import * as React from "react";

/** Lo que `<Tooltip>` comparte con su disparador y su contenido. */
export interface Estado {
  abierto: boolean;
  estado: "closed" | "delayed-open" | "instant-open";
  id: string;
  registrarDisparador: (nodo: HTMLElement | null) => void;
  registrarContenido: (nodo: HTMLElement | null) => void;
  nodos: () => { disparador: HTMLElement | null; contenido: HTMLElement | null };
  cambiar: (abierto: boolean) => void;
  cerrar: () => void;
  alEntrar: () => void;
  alSalir: (x: number, y: number) => void;
  cancelarCierre: () => void;
  cerrarConGracia: () => void;
}

/** El retardo compartido: tras ver un tooltip, los vecinos abren al instante. */
export class Grupo {
  /** `true` mientras el siguiente tooltip debe esperar `delayDuration`. */
  conRetardo = true;
  private temporizador = 0;
  private cerrarAbierto: (() => void) | null = null;

  constructor(
    public delayDuration: number,
    public skipDelayDuration: number,
  ) {}

  configura(delayDuration: number, skipDelayDuration: number) {
    this.delayDuration = delayDuration;
    this.skipDelayDuration = skipDelayDuration;
  }

  /** Solo hay uno abierto: el que abre cierra al anterior. */
  abre(cerrar: () => void) {
    // Primero el vecino: su cierre arma el temporizador, que aquí se desarma.
    if (this.cerrarAbierto !== cerrar) this.cerrarAbierto?.();
    this.cerrarAbierto = cerrar;
    window.clearTimeout(this.temporizador);
    this.conRetardo = false;
  }

  cierra(cerrar: () => void) {
    this.olvida(cerrar);
    window.clearTimeout(this.temporizador);
    this.temporizador = window.setTimeout(() => {
      this.conRetardo = true;
    }, this.skipDelayDuration);
  }

  olvida(cerrar: () => void) {
    if (this.cerrarAbierto === cerrar) this.cerrarAbierto = null;
  }

  desmonta() {
    window.clearTimeout(this.temporizador);
  }
}

/** ¿Hay `popover`? Solo se evalúa en el cliente: el contenido no se pinta en el servidor. */
export const conCapaSuperior = () => "showPopover" in HTMLElement.prototype;

/** Margen al ratón para cruzar del disparador al contenido sin que se cierre. */
export const GRACIA_MS = 150;

/**
 * ¿Sale el puntero del disparador hacia el contenido? Entonces hay un margen
 * para cruzar el hueco; hacia otro lado se cierra en el acto, como el área de
 * gracia de Radix.
 */
export function haciaElContenido(x: number, y: number, contenido: HTMLElement | null) {
  const r = contenido?.getBoundingClientRect();
  return !!r && x >= r.left - 8 && x <= r.right + 8 && y >= r.top - 8 && y <= r.bottom + 8;
}

/**
 * Mientras está abierto, lo cierran un clic fuera, Escape y desplazar lo que
 * contiene al disparador (el tooltip quedaría suelto). Los listeners existen
 * solo mientras está abierto.
 */
export function useDescartar(
  abierto: boolean,
  cerrar: () => void,
  nodos: () => { disparador: HTMLElement | null; contenido: HTMLElement | null },
) {
  React.useEffect(() => {
    if (!abierto) return;
    const fuera = (evento: PointerEvent) => {
      const objetivo = evento.target as Node;
      const { disparador, contenido } = nodos();
      if (!disparador?.contains(objetivo) && !contenido?.contains(objetivo)) cerrar();
    };
    // Como la capa más alta de Radix: en captura sobre `window` (antes que el
    // `document` de un Dialog) y marcado, para que el Escape que quita la pista
    // no cierre también el Sheet o la ficha que la contienen.
    const escape = (evento: KeyboardEvent) => {
      if (evento.key !== "Escape" || evento.defaultPrevented) return;
      evento.preventDefault();
      cerrar();
    };
    const desplazamiento = (evento: Event) => {
      const { disparador } = nodos();
      if (evento.target instanceof Node && disparador && evento.target.contains(disparador)) cerrar();
    };
    document.addEventListener("pointerdown", fuera, true);
    window.addEventListener("keydown", escape, true);
    window.addEventListener("scroll", desplazamiento, { capture: true });
    return () => {
      document.removeEventListener("pointerdown", fuera, true);
      window.removeEventListener("keydown", escape, true);
      window.removeEventListener("scroll", desplazamiento, { capture: true });
    };
  }, [abierto, cerrar, nodos]);
}

/**
 * Dónde va el contenido: el lado pedido si cabe, si no el opuesto, y
 * desplazado a lo largo de ese lado para no salirse de la ventana. Es lo que
 * hacían el popper de Radix y floating-ui con `side`, `sideOffset` y la
 * detección de colisiones por defecto; lo demás que ofrecían no se usaba.
 */
export type Lado = "top" | "right" | "bottom" | "left";

const OPUESTO: Record<Lado, Lado> = { top: "bottom", bottom: "top", left: "right", right: "left" };
/** Distancia mínima al borde de la ventana. */
const MARGEN = 4;

export function colocar(
  ancla: DOMRect,
  contenido: { ancho: number; alto: number },
  ventana: { ancho: number; alto: number },
  lado: Lado,
  separacion: number,
): { lado: Lado; x: number; y: number; origen: string } {
  const { ancho, alto } = contenido;
  const cabe = (l: Lado) =>
    l === "top"
      ? ancla.top - separacion - alto >= MARGEN
      : l === "bottom"
        ? ancla.bottom + separacion + alto <= ventana.alto - MARGEN
        : l === "left"
          ? ancla.left - separacion - ancho >= MARGEN
          : ancla.right + separacion + ancho <= ventana.ancho - MARGEN;
  const final = cabe(lado) || !cabe(OPUESTO[lado]) ? lado : OPUESTO[lado];
  const limitar = (v: number, max: number) => Math.min(Math.max(v, MARGEN), Math.max(MARGEN, max - MARGEN));
  const centroX = ancla.left + ancla.width / 2;
  const centroY = ancla.top + ancla.height / 2;

  // `origen` es el `transform-origin`: la escala sale del disparador (apple-design §7).
  if (final === "top" || final === "bottom") {
    const x = limitar(centroX - ancho / 2, ventana.ancho - ancho);
    const y = final === "top" ? ancla.top - separacion - alto : ancla.bottom + separacion;
    return { lado: final, x, y, origen: `${centroX - x}px ${final === "top" ? alto : 0}px` };
  }
  const y = limitar(centroY - alto / 2, ventana.alto - alto);
  const x = final === "left" ? ancla.left - separacion - ancho : ancla.right + separacion;
  return { lado: final, x, y, origen: `${final === "left" ? ancho : 0}px ${centroY - y}px` };
}
