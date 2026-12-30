import { Geist, Geist_Mono } from "next/font/google";
import localFont from "next/font/local";

/**
 * Las tres familias tipográficas de TenderFlow, declaradas una sola vez.
 *
 * (Se llama `tipografia` y no `fuentes` porque `lib/fuentes.ts` ya es otra
 * cosa: las fuentes de datos de una licitación y cómo se rotula su enlace.)
 *
 * `next/font` sirve cada familia desde el propio dominio; cada llamada tiene que
 * vivir en el ámbito del módulo, y declararla en dos sitios la servía dos veces
 * con dos nombres distintos. Aquí se declaran y `app/layout.tsx` pone sus
 * variables en `<html>`: así las leen `globals.css` y las utilidades
 * `font-sans`, `font-mono` y `font-display` en cualquier superficie.
 *
 * Cada familia tiene un papel, y el papel es la regla (escala tipográfica de
 * `globals.css`):
 * - **sans** (Geist): el texto de la aplicación, cifras de tabla incluidas; el
 *   body ya activa las cifras tabulares, así que importes, fechas y plazos se
 *   alinean sin monoespaciada.
 * - **mono** (Geist Mono): solo identificadores y código — expediente, CPV, ids
 *   externos, claves, hashes, `<code>`, `<kbd>` y atajos.
 * - **display** (Archivo ancha): titulares de 16 px o más y la cifra que manda
 *   en su bloque.
 */

const fuenteSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
  display: "swap",
});

// `preload: false` en la monoespaciada: son 22 KB que se precargaban en cada
// página para códigos y atajos de 12-14 px. Nada de eso es el primer render
// crítico, y el preload competía con la fuente del `h1` y con la imagen del
// hero, que sí lo son. Se sigue usando; solo deja de bloquear la cola.
const fuenteMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
  display: "swap",
  preload: false,
});

/**
 * Titulares y cifras: Archivo en su corte ancho (wdth 112), una grotesca de
 * rotulación. El ancho le da el peso de un rótulo de mapa sin subir de tamaño,
 * y sus cifras tabulares son macizas, que es lo que pide una consola donde
 * manda el número.
 *
 * Va en local y no por `next/font/google` porque Google solo sirve el eje de
 * anchura entero: 90 KB frente a los 26 de este recorte (latin, wdth fijo en
 * 112, wght de 500 a 700), que es menos de lo que pesaba la serif anterior. Se
 * regenera con fonttools: `varLib.instancer wdth=112 wght=500:700` y después
 * `pyftsubset` con las tablas `kern,tnum,lnum,ccmp,mark,locl`. La licencia OFL
 * va al lado del fichero.
 */
const fuenteDisplay = localFont({
  src: "../assets/fonts/archivo-ancha-latin.woff2",
  variable: "--font-display",
  weight: "500 700",
  display: "swap",
  fallback: ["system-ui", "sans-serif"],
});

/** Las tres variables juntas, para la clase de `<html>` del layout raíz. */
export const VARIABLES_FUENTES = [fuenteSans.variable, fuenteMono.variable, fuenteDisplay.variable].join(" ");
