/**
 * Vocabulario compartido de la consola del Radar.
 *
 * El color de las bandas sale de los tokens reales de `globals.css`
 * (`--score-*`) para que la consola no invente una segunda paleta paralela a la
 * del sistema de gráficos. El del plazo no está aquí: es `tonoPlazo`, el mismo
 * de la ficha y el tablero.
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
 * A 768 px, con el rail de 92, quedan 676: menos de lo que piden las columnas
 * fijas y sus huecos. El umbral de JS (`MQ_TABLA_RADAR`) tiene que ser el mismo
 * `lg`, en rem como el de Tailwind, y `radar-grid.test.ts` hace la cuenta.
 *
 * Vive aquí y no en uno de los dos componentes que la usan porque cabecera y
 * fila tienen que compartir exactamente el mismo reparto: si divergen, los
 * rótulos dejan de caer sobre sus datos.
 *
 * La columna del score mide 108 px: la cota (48) y, a su lado, la huella sobre
 * la palabra de la banda («Atractiva», ~51 px a 12 px).
 *
 * El órgano no tiene columna: va en la segunda línea del título, y el ancho que
 * pedía se lo queda la licitación, que es lo que se lee. Así la tabla cabe
 * también con la ficha del expediente abierta al lado, más ancha que el
 * inspector, sin una rejilla aparte.
 *
 * La columna de acciones mide 140 px desde `xl`: descartar + seguir (26 px cada
 * uno, `gap` de 6) + «Ver ficha» suman ~138, y los botones de icono son
 * `flex-none` para no bajar de los 24 px de WCAG 2.5.8. **Entre `lg` y `xl` son
 * cuatro botones**, porque ahí el inspector es un `Sheet` y hace falta el icono
 * que lo abre junto a «Abrir» (`modo`, que sale de `useModoInspector()`): son
 * ~143 px, y la columna pasa a 148. `responsive.spec.ts` lo mide a 1024 px.
 *
 * **A partir de `xl` la tabla no lleva columna de Tecnología**: el inspector
 * anclado se come 432 px y la tecnología pasa a la segunda línea del título.
 */
export const RADAR_GRID =
  "lg:grid-cols-[108px_1fr_132px_100px_96px_148px] xl:grid-cols-[108px_1fr_100px_88px_140px] lg:gap-3 lg:px-3.5";

/** Banda de scoring que devuelve el backend (`Caliente|Atractiva|Tibia|Descarte`). */
const TEXTO_BANDA: Record<string, string> = {
  Caliente: "text-[hsl(var(--score-hot))]",
  Atractiva: "text-[hsl(var(--score-warm))]",
  Tibia: "text-[hsl(var(--score-cold))]",
  Descarte: "text-[hsl(var(--score-skip))]",
};

/** Clase de texto en el color de la banda (la cifra del score). */
export function claseTextoBanda(band: string | null | undefined): string {
  return TEXTO_BANDA[band ?? ""] ?? TEXTO_BANDA.Descarte;
}
