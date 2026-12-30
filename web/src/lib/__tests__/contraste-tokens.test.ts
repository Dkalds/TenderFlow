/**
 * Contraste WCAG de los tokens de color, calculado sobre `globals.css`.
 *
 * La paleta de TenderFlow se diseñó mirando el tema oscuro, donde los mismos
 * HSL dan 7-12:1 sobre el fondo casi negro. Al aplicarlos al tema claro varios
 * quedaban en 2,9-3,4:1 — y no eran decorativos: `--warning` rotula los avisos
 * de calidad del dato, `--score-warm` la banda media del score y `--urgency-*`
 * el semáforo de plazos. Texto informativo por debajo de 4,5:1 (WCAG 1.4.3) y
 * un color de serie por debajo de 3:1 (1.4.11).
 *
 * Corregirlo una vez no sirve de nada si el siguiente retoque de paleta lo
 * deshace, así que este test no comprueba valores literales: **lee los HSL del
 * propio `globals.css`, los convierte a sRGB y recalcula la luminancia
 * relativa**. Aclarar un token vuelve a poner el test en rojo con el ratio
 * exacto en el mensaje, sea cual sea el HSL nuevo. Se comprueban los dos temas
 * (`:root` y `.dark`) porque la regresión puede entrar por cualquiera.
 *
 * La superficie de referencia es `--card`: estos tokens se pintan sobre todo
 * como texto (`text-warning`, `claseTextoBanda(...)`) dentro de
 * tarjetas, tablas y listas. Como relleno sólido solo van en puntos y barras de
 * estado (`bg-success`, `bg-warning`…), que son objeto gráfico: les basta el
 * 3:1 de 1.4.11, y lo cumplen de sobra al pasar el 4,5:1 del texto. Detrás de
 * texto solo van como tinte, y eso se mide aparte («texto sobre su propio
 * tinte»). El fondo de página se comprueba aparte para la rampa corregida, por
 * ser la superficie opaca más oscura del tema claro.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { describe, it, expect } from "vitest";

const CSS = readFileSync(path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../app/globals.css"), "utf8");

/** Umbrales de la norma: 1.4.3 para texto, 1.4.11 para objetos gráficos. */
const AA_TEXTO = 4.5;
const AA_GRAFICO = 3;

type Rgb = readonly [number, number, number];

/**
 * HSL -> sRGB en el rango 0-1. Implementación directa de la fórmula de CSS
 * Color 4; no se usa el navegador (jsdom no calcula color computado sobre
 * variables) ni una librería, porque el cálculo es la mitad de lo que este
 * test tiene que garantizar.
 */
function hslToRgb(h: number, s: number, l: number): Rgb {
  const sat = s / 100;
  const lig = l / 100;
  const a = sat * Math.min(lig, 1 - lig);
  const canal = (n: number): number => {
    const k = (n + h / 30) % 12;
    return lig - a * Math.max(-1, Math.min(k - 3, Math.min(9 - k, 1)));
  };
  return [canal(0), canal(8), canal(4)];
}

/** Luminancia relativa (WCAG 2.x §relative luminance), con el gamma de sRGB. */
function luminanciaRelativa([r, g, b]: Rgb): number {
  const lineal = (v: number): number => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  return 0.2126 * lineal(r) + 0.7152 * lineal(g) + 0.0722 * lineal(b);
}

/** Ratio de contraste (L1 + 0,05) / (L2 + 0,05); va de 1 a 21. */
function ratioContraste(a: Rgb, b: Rgb): number {
  const la = luminanciaRelativa(a);
  const lb = luminanciaRelativa(b);
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
}

/**
 * Devuelve el cuerpo del bloque `selector { ... }`. Los comentarios se quitan
 * antes: la nota que documenta los ratios dentro de `:root` contiene líneas
 * con pinta de declaración y envenenaría el parseo.
 */
function bloque(selector: string): string {
  const sinComentarios = CSS.replace(/\/\*[\s\S]*?\*\//g, "");
  const marca = new RegExp(`${selector}\\s*\\{([^}]*)\\}`);
  const encontrado = marca.exec(sinComentarios);
  if (!encontrado) throw new Error(`No se encontró el bloque de tokens \`${selector}\` en globals.css`);
  return encontrado[1];
}

/**
 * Tokens `--x: <h> <s>% <l>%` del bloque. Se descarta a propósito todo lo que
 * no sea un HSL opaco: `--radius`, las sombras y los tokens con alfa
 * (`--border`, `--input`), que no tienen un ratio definido por sí solos.
 */
function tokensHsl(selector: string): ReadonlyMap<string, Rgb> {
  const mapa = new Map<string, Rgb>();
  const declaracion = /--([\w-]+)\s*:\s*([^;]+);/g;
  let m: RegExpExecArray | null;
  while ((m = declaracion.exec(bloque(selector))) !== null) {
    const hsl = /^(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)%$/.exec(m[2].trim());
    if (hsl) mapa.set(m[1], hslToRgb(Number(hsl[1]), Number(hsl[2]), Number(hsl[3])));
  }
  return mapa;
}

const TEMAS = {
  claro: tokensHsl(":root"),
  oscuro: tokensHsl("\\.dark"),
} as const;

type Tema = keyof typeof TEMAS;

function color(tema: Tema, token: string): Rgb {
  const rgb = TEMAS[tema].get(token);
  if (!rgb) throw new Error(`El token --${token} no existe (o no es un HSL opaco) en el tema ${tema}`);
  return rgb;
}

function ratio(tema: Tema, token: string, superficie: string): number {
  return ratioContraste(color(tema, token), color(tema, superficie));
}

/**
 * Tokens que se renderizan como texto sobre `--card`. La lista es explícita y
 * no derivada del fichero: añadir un token de color nuevo obliga a decidir
 * conscientemente si es texto (4,5:1), objeto gráfico (3:1) o superficie.
 */
const TEXTO_SOBRE_TARJETA = [
  "foreground",
  "card-foreground",
  "muted-foreground",
  "primary",
  "success",
  "warning",
  "info",
  "destructive",
  "urgency-critical",
  "urgency-high",
  "urgency-medium",
  "urgency-low",
  "score-hot",
  "score-warm",
  "score-cold",
  "score-skip",
] as const;

/** Pares texto/superficie que no son la tarjeta pero sí existen en la UI. */
const PARES_PROPIOS = [
  ["popover-foreground", "popover"],
  ["secondary-foreground", "secondary"],
  ["accent-foreground", "accent"],
  ["primary-foreground", "primary"],
] as const;

/**
 * El marco (rail, cabecera de la portada): va igual en los dos temas, así que
 * sus tokens solo están en `:root`. El par `sol`/`rail` es el anillo de foco.
 */
const PARES_DEL_MARCO = [
  ["rail-foreground", "rail"],
  ["rail-muted", "rail"],
  ["sol", "rail"],
  ["sol-foreground", "sol"],
] as const;

/** Las cuatro cotas de la puntuación. En oscuro solo se redefinen las dos bajas. */
const COTAS = ["cota-hot", "cota-warm", "cota-cold", "cota-skip"] as const;

/**
 * La rampa del tema claro se comprueba además contra el fondo de página, que
 * no es blanco puro: es más exigente que la tarjeta, y es el margen que
 * justifica que estos tokens estén por debajo del mínimo teórico.
 */
const RAMPA_CLARA_SOBRE_FONDO = [
  "success",
  "warning",
  "info",
  "urgency-high",
  "urgency-medium",
  "urgency-low",
  "score-hot",
  "score-warm",
  "score-cold",
  "score-skip",
] as const;

describe("calculadora de contraste", () => {
  it("da 21:1 entre negro y blanco y 1:1 contra sí mismo", () => {
    const negro = hslToRgb(0, 0, 0);
    const blanco = hslToRgb(0, 0, 100);
    expect(ratioContraste(negro, blanco)).toBeCloseTo(21, 2);
    expect(ratioContraste(blanco, blanco)).toBeCloseTo(1, 5);
  });

  it("reproduce el gris de referencia de WCAG (#767676 sobre blanco = 4,54:1)", () => {
    // 46,7% de luminosidad neutra es exactamente #767676, el gris que la propia
    // norma usa como ejemplo del límite de AA sobre blanco.
    expect(ratioContraste(hslToRgb(0, 0, 46.27), hslToRgb(0, 0, 100))).toBeCloseTo(4.54, 1);
  });
});

describe("parseo de globals.css", () => {
  it("encuentra los dos temas con la paleta completa", () => {
    for (const tema of ["claro", "oscuro"] as const) {
      expect(TEMAS[tema].size).toBeGreaterThan(20);
      expect(TEMAS[tema].has("card")).toBe(true);
      expect(TEMAS[tema].has("warning")).toBe(true);
    }
  });

  it("descarta los tokens con alfa y los que no son color", () => {
    expect(TEMAS.claro.has("border")).toBe(false);
    expect(TEMAS.claro.has("radius")).toBe(false);
  });

  it("no confunde `.dark` con `:root`", () => {
    expect(TEMAS.claro.get("card")).not.toEqual(TEMAS.oscuro.get("card"));
  });
});

describe.each(["claro", "oscuro"] as const)("tema %s", (tema) => {
  it.each(TEXTO_SOBRE_TARJETA)("--%s pasa 4,5:1 como texto sobre la tarjeta", (token) => {
    const medido = ratio(tema, token, "card");
    expect(medido, `--${token} da ${medido.toFixed(2)}:1 sobre --card (mínimo ${AA_TEXTO})`).toBeGreaterThanOrEqual(
      AA_TEXTO,
    );
  });

  it.each(PARES_PROPIOS)("--%s pasa 4,5:1 sobre --%s", (token, superficie) => {
    const medido = ratio(tema, token, superficie);
    expect(
      medido,
      `--${token} da ${medido.toFixed(2)}:1 sobre --${superficie} (mínimo ${AA_TEXTO})`,
    ).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  it("todos los --chart-* pasan 3:1 sobre la tarjeta", () => {
    const flojos = [...TEMAS[tema].keys()]
      .filter((token) => /^chart-\d+$/.test(token))
      .map((token) => ({ token, medido: ratio(tema, token, "card") }))
      .filter(({ medido }) => medido < AA_GRAFICO)
      .map(({ token, medido }) => `--${token}: ${medido.toFixed(2)}:1`);
    expect(flojos, `series por debajo de ${AA_GRAFICO}:1 sobre --card`).toEqual([]);
  });

  it("la paleta de series no está vacía", () => {
    expect([...TEMAS[tema].keys()].filter((t) => /^chart-\d+$/.test(t)).length).toBeGreaterThanOrEqual(10);
  });
});

describe("tema claro sobre el fondo de página", () => {
  it.each(RAMPA_CLARA_SOBRE_FONDO)("--%s aguanta 4,5:1 también sobre --background", (token) => {
    const medido = ratio("claro", token, "background");
    expect(
      medido,
      `--${token} da ${medido.toFixed(2)}:1 sobre --background (mínimo ${AA_TEXTO})`,
    ).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  it("--chart-3 llega al 3:1 de objeto gráfico también sobre el fondo de página", () => {
    const medido = ratio("claro", "chart-3", "background");
    expect(medido, `--chart-3 da ${medido.toFixed(2)}:1 sobre --background`).toBeGreaterThanOrEqual(AA_GRAFICO);
  });
});

/**
 * Chips, badges y paginación pintan el token como texto **sobre su propio
 * tinte** (`bg-primary-selected text-primary`, `bg-warning/15 text-warning`…). El
 * tinte aclara la superficie y el ratio cae ~0,9 puntos respecto al fondo
 * limpio: es lo que el E2E de axe marcaba en el Radar y el Detalle. Se mide
 * sobre el fondo de página, la superficie opaca más oscura, con el tinte más
 * denso que usa el árbol para texto (16 %).
 */
const TINTE_MAXIMO = 0.16;
const TEXTO_SOBRE_SU_TINTE = ["primary", "success", "warning", "info", "score-warm"] as const;

function mezcla(frente: Rgb, fondo: Rgb, alfa: number): Rgb {
  return [0, 1, 2].map((i) => frente[i] * alfa + fondo[i] * (1 - alfa)) as unknown as Rgb;
}

/**
 * Alfa de un tinte con nombre de `primary` (`--color-primary-hover: hsl(var(--primary) / 0.05)`,
 * F10). Se lee del propio `globals.css` por lo mismo que los HSL: si alguien
 * sube el tinte de la fila activa, las pilas de abajo se recalculan solas.
 */
function alfaTinte(nombre: string): number {
  const m = new RegExp(String.raw`--color-primary-${nombre}\s*:\s*hsl\(var\(--primary\)\s*/\s*([\d.]+)\)`).exec(CSS);
  if (!m) throw new Error(`No se encontró el tinte --color-primary-${nombre} en globals.css`);
  return Number(m[1]);
}
const HOVER = alfaTinte("hover");
const SELECCIONADO = alfaTinte("selected");
const SUAVE = alfaTinte("soft");

describe("escala de tintes de primary", () => {
  it("va de menos a más y el más denso no pasa del tinte máximo medido", () => {
    expect(HOVER).toBeLessThan(SELECCIONADO);
    expect(SELECCIONADO).toBeLessThan(SUAVE);
    expect(SUAVE).toBeLessThanOrEqual(TINTE_MAXIMO);
  });
});

describe("tema claro: texto sobre su propio tinte", () => {
  it.each(TEXTO_SOBRE_SU_TINTE)(`--%s pasa 4,5:1 sobre un tinte del ${TINTE_MAXIMO * 100} %% de sí mismo`, (token) => {
    const tinta = color("claro", token);
    const superficie = mezcla(tinta, color("claro", "background"), TINTE_MAXIMO);
    const medido = ratioContraste(tinta, superficie);
    expect(medido, `--${token} da ${medido.toFixed(2)}:1 sobre su tinte`).toBeGreaterThanOrEqual(AA_TEXTO);
  });
});

/**
 * El plazo vencido de la tarjeta del tablero (`pursuit-card.tsx`): rojo sobre su
 * tinte del 10 % en claro. En oscuro ese tinte no llega a 4,5:1 y el chip se
 * queda en borde y texto, que es el caso «sobre la tarjeta» de arriba.
 */
it("tema claro: --urgency-critical pasa 4,5:1 sobre su tinte del 10 % en la tarjeta", () => {
  const tinta = color("claro", "urgency-critical");
  const medido = ratioContraste(tinta, mezcla(tinta, color("claro", "card"), 0.1));
  expect(medido, `--urgency-critical da ${medido.toFixed(2)}:1 sobre su tinte`).toBeGreaterThanOrEqual(AA_TEXTO);
});

/**
 * El gris secundario sobre la pila más densa que axe encontró en la UI: el
 * badge neutro de `StatusBadge` (`bg-muted-foreground/10 text-muted-foreground`)
 * dentro de la fila activa de una tabla (`bg-primary-selected`), sobre el fondo de
 * página. Con `--muted-foreground` al 40 % daba 4,04:1 en /detalle.
 */
describe("tema claro: gris secundario sobre el badge neutro de una fila activa", () => {
  it("--muted-foreground pasa 4,5:1 sobre muted/10 encima de la fila activa", () => {
    const tinta = color("claro", "muted-foreground");
    const fila = mezcla(color("claro", "primary"), color("claro", "background"), SELECCIONADO);
    const superficie = mezcla(tinta, fila, 0.1);
    const medido = ratioContraste(tinta, superficie);
    expect(medido, `--muted-foreground da ${medido.toFixed(2)}:1 sobre el badge neutro`).toBeGreaterThanOrEqual(
      AA_TEXTO,
    );
  });
});

/**
 * Pilas de tintes del Radar (axe `color-contrast`, /radar, 2026-09-19). Los
 * tintes se suman: un texto sobre su tinte dentro de la fila activa
 * (`bg-primary-selected`) queda por debajo de lo que el test de «su propio tinte»
 * mide sobre la página limpia.
 */
describe("tema claro: el Radar sobre sus filas tintadas", () => {
  const fila = (alfa: number) => mezcla(color("claro", "primary"), color("claro", "background"), alfa);

  // La cifra del score (`radar-fila.tsx`) sobre la fila activa y en hover.
  it.each(["score-hot", "score-warm", "score-cold", "score-skip"] as const)(
    "--%s pasa 4,5:1 sobre la fila activa (primary-selected) y en hover (primary-hover)",
    (token) => {
      for (const alfa of [HOVER, SELECCIONADO]) {
        const medido = ratioContraste(color("claro", token), fila(alfa));
        expect(medido, `--${token} da ${medido.toFixed(2)}:1 sobre primary al ${alfa * 100} %`).toBeGreaterThanOrEqual(
          AA_TEXTO,
        );
      }
    },
  );

  // «Abrir» (`radar-acciones.tsx`): `bg-primary-hover`, `hover:bg-primary-selected`,
  // dentro de la fila activa.
  it.each([HOVER, SELECCIONADO])("--primary pasa 4,5:1 sobre un tinte del %s dentro de la fila activa", (alfa) => {
    const tinta = color("claro", "primary");
    const medido = ratioContraste(tinta, mezcla(tinta, fila(SELECCIONADO), alfa));
    expect(medido, `--primary da ${medido.toFixed(2)}:1`).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  // Recuento del segmento activo (`radar-controles.tsx`): `bg-primary-selected`
  // sobre `bg-secondary`, más oscuro que la página.
  it("--primary pasa 4,5:1 sobre primary-selected encima de --secondary", () => {
    const tinta = color("claro", "primary");
    const medido = ratioContraste(tinta, mezcla(tinta, color("claro", "secondary"), SELECCIONADO));
    expect(medido, `--primary da ${medido.toFixed(2)}:1`).toBeGreaterThanOrEqual(AA_TEXTO);
  });
});

/**
 * El plazo de /detalle («24 d para cierre», `plazoVisual`) sobre la fila
 * marcada o en hover (`primary-hover`) y sobre la abierta (`primary-selected`).
 * Lo destapó el E2E de axe al seleccionar filas (2026-12-01): daba 4,04-4,42.
 */
describe("tema claro: el plazo sobre las filas tintadas de /detalle", () => {
  it.each(["urgency-critical", "urgency-high", "urgency-medium", "urgency-low"] as const)(
    "--%s pasa 4,5:1 sobre la fila en hover o marcada y sobre la abierta",
    (token) => {
      for (const alfa of [HOVER, SELECCIONADO]) {
        const fila = mezcla(color("claro", "primary"), color("claro", "background"), alfa);
        const medido = ratioContraste(color("claro", token), fila);
        expect(medido, `--${token} da ${medido.toFixed(2)}:1 sobre primary al ${alfa * 100} %`).toBeGreaterThanOrEqual(
          AA_TEXTO,
        );
      }
    },
  );
});

describe("el marco y las cotas", () => {
  it.each(PARES_DEL_MARCO)("--%s pasa 4,5:1 sobre --%s", (token, superficie) => {
    expect(ratio("claro", token, superficie)).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  it.each(COTAS)("--%s-foreground pasa 4,5:1 sobre su cota en los dos temas", (cota) => {
    const de = (tema: Tema, token: string) => TEMAS[tema].get(token) ?? color("claro", token);
    for (const tema of ["claro", "oscuro"] as const) {
      const medido = ratioContraste(de(tema, `${cota}-foreground`), de(tema, cota));
      expect(medido, `--${cota} da ${medido.toFixed(2)}:1 en el tema ${tema}`).toBeGreaterThanOrEqual(AA_TEXTO);
    }
  });
});
