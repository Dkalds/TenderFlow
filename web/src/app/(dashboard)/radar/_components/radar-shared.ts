/**
 * Vocabulario compartido de la consola del Radar.
 *
 * Colores y rampas salen de los tokens reales de `globals.css` — bandas de
 * scoring (`--score-*`) y semáforo de urgencia (`--urgency-*`) — para que la
 * consola no invente una segunda paleta paralela a la del sistema de gráficos.
 *
 * Se entregan como **clases** y no como colores sueltos para un `style`:
 * `style-src` no lleva `'unsafe-inline'` (C2.8,
 * `scripts/check_inline_styles.py`). Las cadenas van enteras y literales,
 * porque el JIT de Tailwind solo ve lo que está escrito.
 */

/**
 * Rejilla de la tabla — solo a partir de `lg`. Por debajo no hay rejilla: la
 * fila es una ficha en columna (ver `radar-fila.tsx`), y la cabecera de columnas
 * desaparece porque no habría columnas que rotular.
 *
 * A 768 px, con el rail de 84, quedan 684: menos de lo que piden las columnas
 * fijas y sus huecos. El umbral de JS (`MQ_TABLA_RADAR`) tiene que ser el mismo
 * `lg`, en rem como el de Tailwind, y `radar-grid.test.ts` hace la cuenta.
 *
 * Vive aquí y no en uno de los dos componentes que la usan porque cabecera y
 * fila tienen que compartir exactamente el mismo reparto: si divergen, los
 * rótulos dejan de caer sobre sus datos.
 *
 * La columna del score mide 108 px: la cota (48) y, a su lado, la huella sobre
 * la palabra de la banda («Atractiva», ~47 px a 11 px).
 *
 * El órgano no tiene columna: va en la segunda línea del título, y el ancho que
 * pedía se lo queda la licitación, que es lo que se lee. Así la tabla cabe
 * también con la ficha del expediente abierta al lado, más ancha que el
 * inspector, sin una rejilla aparte.
 *
 * La columna de acciones mide 116 px: descartar + seguir (26 px cada uno, `gap`
 * de 6) + «Abrir» suman ~113, y los botones de icono son `flex-none` para no
 * bajar de los 24 px de WCAG 2.5.8. **Entre `lg` y `xl` hay un cuarto botón**,
 * «Ver ficha», porque ahí el inspector es un `Sheet` y no hay otro disparador
 * (`conFicha`, que sale de `useModoInspector()`): son ~143 px, y la columna pasa
 * a 148. `responsive.spec.ts` lo mide a 1024 px.
 *
 * **A partir de `xl` la tabla no lleva columna de Tecnología**: el inspector
 * anclado se come 432 px y la tecnología pasa a la segunda línea del título.
 */
export const RADAR_GRID =
  "lg:grid-cols-[108px_1fr_132px_100px_96px_148px] xl:grid-cols-[108px_1fr_100px_88px_116px] lg:gap-3 lg:px-3.5";

/** Banda de scoring que devuelve el backend (`Caliente|Atractiva|Tibia|Descarte`). */
const TEXTO_BANDA: Record<string, string> = {
  Caliente: "text-[hsl(var(--score-hot))]",
  Atractiva: "text-[hsl(var(--score-warm))]",
  Tibia: "text-[hsl(var(--score-cold))]",
  Descarte: "text-[hsl(var(--score-skip))]",
};

const FONDO_BANDA: Record<string, string> = {
  Caliente: "bg-[hsl(var(--score-hot))]",
  Atractiva: "bg-[hsl(var(--score-warm))]",
  Tibia: "bg-[hsl(var(--score-cold))]",
  Descarte: "bg-[hsl(var(--score-skip))]",
};

/** Clase de texto en el color de la banda (la cifra del score). */
export function claseTextoBanda(band: string | null | undefined): string {
  return TEXTO_BANDA[band ?? ""] ?? TEXTO_BANDA.Descarte;
}

/** Clase de fondo en el color de la banda (la marca lateral de la fila activa). */
export function claseFondoBanda(band: string | null | undefined): string {
  return FONDO_BANDA[band ?? ""] ?? FONDO_BANDA.Descarte;
}

export interface Urgency {
  /** Clase de texto del semáforo (la cifra de días). */
  texto: string;
  /** Clase de fondo del semáforo (la mecha). */
  fondo: string;
  /** Ancho de la mecha: cuánto queda. Cuatro tramos, así que una clase. */
  ancho: string;
}

/**
 * Semáforo de plazo. Los cortes (5 · 12 · 25 días) son los mismos que usa el
 * resto del producto para hablar de urgencia; el color viene de los tokens
 * `--urgency-*`: rojo y ámbar para lo que aprieta, gris para lo que no, y no
 * cruzan la paleta categórica.
 */
export function urgency(days: number | null): Urgency {
  if (days == null) return { texto: "text-muted-foreground", fondo: "bg-muted-foreground", ancho: "w-0" };
  if (days <= 5) {
    return {
      texto: "text-[hsl(var(--urgency-critical))]",
      fondo: "bg-[hsl(var(--urgency-critical))]",
      ancho: "w-[96%]",
    };
  }
  if (days <= 12) {
    return {
      texto: "text-[hsl(var(--urgency-high))]",
      fondo: "bg-[hsl(var(--urgency-high))]",
      ancho: "w-[74%]",
    };
  }
  if (days <= 25) {
    return {
      texto: "text-[hsl(var(--urgency-medium))]",
      fondo: "bg-[hsl(var(--urgency-medium))]",
      ancho: "w-[48%]",
    };
  }
  return {
    texto: "text-[hsl(var(--urgency-low))]",
    fondo: "bg-[hsl(var(--urgency-low))]",
    ancho: "w-[22%]",
  };
}
