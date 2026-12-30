/**
 * La marca de Outvey en un solo sitio: el dibujo del símbolo y los colores que
 * hoy lleva fuera del navegador.
 *
 * Aquí vive la única copia que puede importar código: `TenderFlowLogo` en la
 * consola, y las imágenes OG y `global-error`, que se pintan fuera del árbol de
 * estilos y no pueden leer variables CSS.
 *
 * Solo constantes y sin JSX, para que lo importen también las rutas de imagen
 * (Satori) sin arrastrar React DOM. `public/favicon.svg` es un estático y no
 * puede importar este módulo: si cambia el dibujo o el color, se cambia a mano
 * allí también; `services/email_html.py` lleva su propia copia para el correo.
 */

/** Caja del símbolo: el disco, de radio 12, la llena entera. */
export const MARCA_VIEWBOX = "0 0 24 24" as const;

/** El disco (la O) con la V recortada. Va en el color del texto. */
export const MARCA_CUERPO = "M2.68 4.44 A12 12 0 1 0 21.32 4.44 L12 20.57 Z" as const;

/** La cuña que cierra el disco, separada por la línea de la V. Va siempre en `sol`. */
export const MARCA_CUNA = "M3.91 3.13 A12 12 0 0 1 20.09 3.13 L12 17.14 Z" as const;

/**
 * Colores de la marca fuera del navegador (hex, sin variables CSS). Cada uno es
 * un token de `globals.css`; lo comprueba `marca.test.ts`.
 *
 * - `sol`: la cuña del símbolo.
 * - `brand`: verde pino, el `--primary` del tema claro.
 * - `acento`: el `--primary` del tema oscuro, para lo que va sobre `tinta`.
 * - `tinta`: el fondo oscuro de las OG, del favicon y de `global-error`.
 * - `papel`: el texto claro sobre `tinta`, y el disco del símbolo ahí.
 * - `gris`: el texto secundario sobre `tinta`.
 */
export const MARCA_HEX = {
  sol: "#FBD037",
  brand: "#09674E",
  acento: "#52CB97",
  tinta: "#0B1312",
  papel: "#EBF0EC",
  gris: "#A4B2AB",
} as const;

/** Nombre del producto tal como se escribe en el wordmark. */
export const MARCA_NOMBRE = "Outvey" as const;
