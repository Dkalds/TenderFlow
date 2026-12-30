/**
 * Los tokens de color de `globals.css` y su contraste WCAG. Se lee la hoja y se
 * calcula aquí porque jsdom no computa colores sobre variables CSS.
 */
import { readFileSync } from "node:fs";
import path from "node:path";

export type Rgb = readonly [number, number, number];
export type Tema = "claro" | "oscuro";

// Sin comentarios: los que documentan ratios tienen líneas con pinta de declaración.
export const HOJA = readFileSync(path.resolve(__dirname, "../app/globals.css"), "utf8").replace(
  /\/\*[\s\S]*?\*\//g,
  "",
);

/** HSL -> sRGB en el rango 0-1 (fórmula de CSS Color 4). */
export function hslToRgb(h: number, s: number, l: number): Rgb {
  const lig = l / 100;
  const a = (s / 100) * Math.min(lig, 1 - lig);
  const canal = (n: number): number => {
    const k = (n + h / 30) % 12;
    return lig - a * Math.max(-1, Math.min(k - 3, Math.min(9 - k, 1)));
  };
  return [canal(0), canal(8), canal(4)];
}

/**
 * Tokens `--x: <h> <s>% <l>%` del bloque. Fuera lo que no sea un HSL opaco:
 * `--radius`, las sombras y los tokens con alfa no tienen un ratio por sí solos.
 */
function tokensHsl(selector: string): ReadonlyMap<string, Rgb> {
  const cuerpo = new RegExp(`${selector}\\s*\\{([^}]*)\\}`).exec(HOJA)?.[1] ?? "";
  const declaracion = /--([\w-]+)\s*:\s*([\d.]+)\s+([\d.]+)%\s+([\d.]+)%\s*;/g;
  return new Map(
    Array.from(cuerpo.matchAll(declaracion), ([, token, h, s, l]) => [
      token,
      hslToRgb(Number(h), Number(s), Number(l)),
    ]),
  );
}

export const TEMAS = { claro: tokensHsl(":root"), oscuro: tokensHsl("\\.dark") } as const;

export function color(tema: Tema, token: string): Rgb {
  const rgb = TEMAS[tema].get(token);
  if (!rgb) throw new Error(`El token --${token} no existe (o no es un HSL opaco) en el tema ${tema}`);
  return rgb;
}

/** Luminancia relativa (WCAG 2.x), con el gamma de sRGB. */
function luminanciaRelativa(rgb: Rgb): number {
  const [r, g, b] = rgb.map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Ratio de contraste; va de 1 a 21. */
export function ratioContraste(a: Rgb, b: Rgb): number {
  const [oscuro, claro] = [luminanciaRelativa(a), luminanciaRelativa(b)].sort((x, y) => x - y);
  return (claro + 0.05) / (oscuro + 0.05);
}

/** `frente` con opacidad `alfa` pintado sobre `fondo`. */
export function mezcla(frente: Rgb, fondo: Rgb, alfa: number): Rgb {
  const canal = (i: 0 | 1 | 2) => frente[i] * alfa + fondo[i] * (1 - alfa);
  return [canal(0), canal(1), canal(2)];
}
