/**
 * Piel propia de la portada: las clases que aparecen en más de un bloque de la
 * landing y en ningún otro sitio. Lo que comparte con el resto de la superficie
 * pública —los CTA, el titular de página— vive en `piel-publica.ts`; una clase
 * que solo usa un bloque se queda en su bloque.
 */

/* Ancho de lectura de la portada, el mismo de la cabecera y el pie. */
export const ANCHO = "mx-auto w-full max-w-6xl px-6";

/* Titular de sección de la portada. */
export const H2_LANDING =
  "font-display text-3xl leading-[1.08] font-semibold tracking-[-0.025em] text-balance md:text-4xl";

/* Entrada del hero: única animación de la página, una vez por visita, con
 * cadencia de 60 ms vía `tf-stagger` en el contenedor. El resto se pinta quieto
 * y legible desde el primer frame. */
export const ENTRADA_HERO = "animate-in fade-in-0 slide-in-from-bottom-2 anim-duration-500";
