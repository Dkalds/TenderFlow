/**
 * Las cajas de la pantalla, que comparten la vista y su esqueleto de ruta: si
 * midieran distinto, el mapa saltaría al llegar los datos.
 *
 * Con la columna a 56 rem o más el mapa va tumbado y la ficha encima; más
 * estrecha, de pie, y la ficha monta sobre su borde.
 */
export const RAIZ = "bg-rail @container flex min-h-full flex-col outline-none";
export const CARTA = "relative @4xl:max-h-[904px] @4xl:min-h-[640px] @4xl:grow-[999]";
/** Con menos de 51 rem, a 320 px, la orilla sube hasta la frase de la portada. */
export const MAPA =
  "dark bg-rail text-foreground relative h-[clamp(51rem,229cqw,56rem)] @4xl:absolute @4xl:inset-0 @4xl:h-auto";
export const LIENZO =
  "absolute inset-0 bg-[url(/costa/alta.svg)] bg-[length:100%_100%] @4xl:bg-[url(/costa/ancha.svg)]";
export const PORTADA =
  "relative z-10 flex w-fit flex-col items-start px-4 pt-5 md:px-7 md:pt-19 @4xl:absolute @4xl:top-[min(94px,10.4vh)] @4xl:left-7 @4xl:p-0";
/** Lo que va bajo el mapa: una lista en una pantalla estrecha y una fila en una ancha. */
export const FRANJA =
  "dark bg-rail text-foreground grid grow gap-x-6 px-4 py-2 md:px-7 @4xl:min-h-[136px] @4xl:content-center @4xl:py-0 @6xl:gap-x-8";
