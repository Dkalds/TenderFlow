/**
 * Contraste WCAG de los tokens de color, recalculado sobre `globals.css`: no se
 * fijan valores literales, así que aclarar un token pone el test en rojo con su
 * ratio, sea cual sea el HSL nuevo y en cualquiera de los dos temas.
 *
 * La superficie de referencia es `--card`: estos tokens se pintan sobre todo como
 * texto dentro de tarjetas, tablas y listas. Como relleno sólido solo van en
 * puntos y barras, que son objeto gráfico y pasan de sobra su 3:1; detrás de
 * texto van como tinte, y eso se mide aparte con cada pila que existe en la UI.
 */
import { describe, it, expect } from "vitest";
import { HOJA, type Rgb, TEMAS, type Tema, color, hslToRgb, mezcla, ratioContraste } from "@/test/contraste";

/** Umbrales de la norma: 1.4.3 para texto, 1.4.11 para objetos gráficos. */
const AA_TEXTO = 4.5;
const AA_GRAFICO = 3;

/**
 * Lista explícita y no derivada del fichero: un token de color nuevo obliga a
 * decidir si es texto (4,5:1), objeto gráfico (3:1) o superficie.
 */
const PARES_DE_TEXTO = [
  ...[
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
  ].map((token) => [token, "card"]),
  ["popover-foreground", "popover"],
  ["secondary-foreground", "secondary"],
  ["accent-foreground", "accent"],
  ["primary-foreground", "primary"],
];

describe("calculadora de contraste", () => {
  const blanco = hslToRgb(0, 0, 100);
  it.each([
    ["negro sobre blanco", hslToRgb(0, 0, 0), 21, 2],
    ["blanco sobre blanco", blanco, 1, 5],
    // #767676, el ejemplo de la propia norma para el límite de AA.
    ["el gris de referencia de WCAG sobre blanco", hslToRgb(0, 0, 46.27), 4.54, 1],
  ])("%s", (_caso, tinta, ratio, decimales) => {
    expect(ratioContraste(tinta, blanco)).toBeCloseTo(ratio, decimales);
  });

  it("no confunde `.dark` con `:root`", () => {
    expect(color("claro", "card")).not.toEqual(color("oscuro", "card"));
  });
});

describe.each(["claro", "oscuro"] as const)("tema %s", (tema) => {
  it.each(PARES_DE_TEXTO)("--%s pasa 4,5:1 como texto sobre --%s", (token, superficie) => {
    expect(ratioContraste(color(tema, token), color(tema, superficie))).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  // El borde es lo único que dice dónde está un campo vacío, y el relleno, que hay un interruptor apagado.
  it.each(["card", "popover", "background"])("--input pasa 3:1 como borde de un campo sobre --%s", (superficie) => {
    expect(ratioContraste(color(tema, "input"), color(tema, superficie))).toBeGreaterThanOrEqual(AA_GRAFICO);
  });

  it("todos los --chart-* pasan 3:1 sobre la tarjeta", () => {
    const series = [...TEMAS[tema].keys()].filter((token) => /^chart-\d+$/.test(token));
    expect(series.length).toBeGreaterThanOrEqual(10);
    for (const token of series) {
      expect(ratioContraste(color(tema, token), color(tema, "card")), token).toBeGreaterThanOrEqual(AA_GRAFICO);
    }
  });
});

/** Alfa de un tinte con nombre (`--color-primary-hover: hsl(var(--primary) / 0.05)`). */
function alfaTinte(nombre: string): number {
  const m = new RegExp(String.raw`--color-primary-${nombre}\s*:\s*hsl\(var\(--primary\)\s*/\s*([\d.]+)\)`).exec(HOJA);
  if (!m) throw new Error(`No se encontró el tinte --color-primary-${nombre} en globals.css`);
  return Number(m[1]);
}
const HOVER = alfaTinte("hover");
const SELECCIONADO = alfaTinte("selected");
/** El tinte más denso que la UI pone detrás de texto. */
const TINTE_MAXIMO = 0.16;

it("la escala de tintes de primary va de menos a más y no pasa del máximo medido", () => {
  const suave = alfaTinte("soft");
  expect(HOVER).toBeLessThan(SELECCIONADO);
  expect(SELECCIONADO).toBeLessThan(suave);
  expect(suave).toBeLessThanOrEqual(TINTE_MAXIMO);
});

describe("tema claro: texto sobre superficies tintadas", () => {
  const pagina = color("claro", "background");
  const tarjeta = color("claro", "card");
  const tinte = (token: string, fondo: Rgb, alfa: number) => mezcla(color("claro", token), fondo, alfa);
  const fila = (alfa: number) => tinte("primary", pagina, alfa);

  const SCORES = ["score-hot", "score-warm", "score-cold", "score-skip"];
  const PLAZOS = ["urgency-critical", "urgency-high", "urgency-medium", "urgency-low"];

  const PILAS: [string, string[], (token: string) => Rgb][] = [
    // No es blanco puro: más exigente que la tarjeta.
    ["el fondo de página", ["success", "warning", "info", ...PLAZOS.slice(1), ...SCORES], () => pagina],
    [
      "su propio tinte máximo (chips, badges, paginación)",
      ["primary", "success", "warning", "info", "score-warm"],
      (token) => tinte(token, pagina, TINTE_MAXIMO),
    ],
    // `pursuit-card.tsx`. En oscuro el chip se queda en borde y texto: no llegaría.
    ["su tinte del 10 % en la tarjeta", ["urgency-critical"], (token) => tinte(token, tarjeta, 0.1)],
    // `StatusBadge` neutro dentro de la fila activa de una tabla.
    ["el badge neutro de una fila activa", ["muted-foreground"], (token) => tinte(token, fila(SELECCIONADO), 0.1)],
    // La cifra del score en el Radar y el plazo en /detalle.
    ["la fila en hover o marcada", [...SCORES, ...PLAZOS], () => fila(HOVER)],
    ["la fila activa o abierta", [...SCORES, ...PLAZOS], () => fila(SELECCIONADO)],
    // `radar-acciones.tsx`.
    ["«Abrir» en la fila activa", ["primary"], (token) => tinte(token, fila(SELECCIONADO), HOVER)],
    ["«Abrir» con el ratón encima, en la fila activa", ["primary"], (t) => tinte(t, fila(SELECCIONADO), SELECCIONADO)],
    // `radar-controles.tsx`.
    ["el recuento del segmento activo", ["primary"], (t) => tinte(t, color("claro", "secondary"), SELECCIONADO)],
  ];

  it.each(PILAS.flatMap(([donde, tokens, superficie]) => tokens.map((token) => [token, donde, superficie] as const)))(
    "--%s pasa 4,5:1 sobre %s",
    (token, _donde, superficie) => {
      expect(ratioContraste(color("claro", token), superficie(token))).toBeGreaterThanOrEqual(AA_TEXTO);
    },
  );

  it("--chart-3 llega al 3:1 de objeto gráfico también sobre el fondo de página", () => {
    expect(ratioContraste(color("claro", "chart-3"), pagina)).toBeGreaterThanOrEqual(AA_GRAFICO);
  });
});

describe("tema oscuro: texto sobre superficies tintadas", () => {
  // Los chips de la Agenda, la watchlist y las decisiones: `bg-x/10 text-x` en una
  // tarjeta o en la página. El rojo no llega en popovers ni en la fila activa, y
  // por eso ahí va sin relleno (`ui/badge.tsx`).
  it.each(
    ["primary", "success", "warning", "info", "destructive", "muted-foreground"].flatMap((token) =>
      ["card", "background"].map((superficie) => [token, superficie] as const),
    ),
  )("--%s pasa 4,5:1 sobre su tinte del 10 %% en --%s", (token, superficie) => {
    const tinta = color("oscuro", token);
    expect(ratioContraste(tinta, mezcla(tinta, color("oscuro", superficie), 0.1))).toBeGreaterThanOrEqual(AA_TEXTO);
  });
});

describe.each(["claro", "oscuro"] as const)("las tiras de la Agenda, tema %s", (tema) => {
  const DIAS = Array.from({ length: 15 }, (_, indice) => indice + 1);
  /** El día está cerca hasta el 7. La mezcla es la de `dia-cerca-*` y `dia-lejos-*` en `globals.css`. */
  const cerca = (dia: number) => dia <= 7;
  const fondo = (dia: number): Rgb =>
    cerca(dia)
      ? mezcla(color(tema, "dia-7"), color(tema, "dia-1"), (dia - 1) / 6)
      : mezcla(color(tema, "dia-15"), color(tema, "dia-8"), (dia - 8) / 7);
  const tinta = (dia: number) => color(tema, cerca(dia) ? "dia-cerca-foreground" : "dia-lejos-foreground");

  it("la mezcla que se mide aquí es la que pinta la hoja", () => {
    expect(HOJA).toContain("hsl(var(--dia-7)) calc((--value(integer) - 1) / 6 * 100%), hsl(var(--dia-1))");
    expect(HOJA).toContain("hsl(var(--dia-15)) calc((--value(integer) - 8) / 7 * 100%), hsl(var(--dia-8))");
    expect(HOJA).toContain("hsl(var(--destructive)) 10%, hsl(var(--card))");
  });

  it.each(DIAS)("el rótulo del día %i pasa 4,5:1 sobre su tira, también con el puntero encima", (dia) => {
    expect(ratioContraste(tinta(dia), fondo(dia))).toBeGreaterThanOrEqual(AA_TEXTO);
    // `hover:bg-current/6` en `tira.tsx`.
    expect(ratioContraste(tinta(dia), mezcla(tinta(dia), fondo(dia), 0.06))).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  it("lo cercano es lo que más se separa del papel, y se va apagando día a día", () => {
    const separacion = DIAS.map((dia) => ratioContraste(fondo(dia), color(tema, "background")));
    expect(separacion).toEqual([...separacion].sort((a, b) => b - a));
  });

  it("lo atrasado se lee sobre su rojo pálido", () => {
    const palido = mezcla(color(tema, "destructive"), color(tema, "card"), 0.1);
    expect(ratioContraste(color(tema, "destructive"), palido)).toBeGreaterThanOrEqual(AA_TEXTO);
  });
});

describe("el marco y las cotas", () => {
  // El marco (rail, cabecera de la portada) va igual en los dos temas: sus tokens
  // solo están en `:root`. El par `sol`/`rail` es el anillo de foco.
  it.each([
    ["rail-foreground", "rail"],
    ["rail-muted", "rail"],
    ["sol", "rail"],
    ["sol-foreground", "sol"],
  ])("--%s pasa 4,5:1 sobre --%s", (token, superficie) => {
    expect(ratioContraste(color("claro", token), color("claro", superficie))).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  // La costa del Resumen y lo que va debajo (`resumen/_lib/marco.ts`): `.dark` puesto
  // en los dos temas y el marco de fondo. `orilla` y `sol` son titular y también puntos.
  it.each(["orilla", "sol", "foreground", "rail-foreground", "rail-muted", "muted-foreground", "primary"])(
    "--%s de `.dark` pasa 4,5:1 sobre --rail",
    (token) => {
      // Lo que el oscuro no redefine se hereda de `:root`.
      const tinta = TEMAS.oscuro.get(token) ?? color("claro", token);
      expect(ratioContraste(tinta, color("claro", "rail"))).toBeGreaterThanOrEqual(AA_TEXTO);
    },
  );

  it("--input de `.dark` pasa 3:1 como borde de un campo del marco", () => {
    expect(ratioContraste(color("oscuro", "input"), color("claro", "rail"))).toBeGreaterThanOrEqual(AA_GRAFICO);
  });

  // Dirección › Detalle: los cuatro primeros estratos cambian con el tema; el quinto
  // y el rail llevan `dark` en los dos.
  it.each(["claro", "oscuro"] as const)("el texto pasa 4,5:1 sobre los estratos de Detalle, tema %s", (tema) => {
    for (const estrato of ["estrato-1", "estrato-2", "estrato-3", "estrato-4"]) {
      const medido = ratioContraste(color(tema, "foreground"), color(tema, estrato));
      expect(medido, estrato).toBeGreaterThanOrEqual(AA_TEXTO);
    }
    for (const estrato of ["estrato-5", "rail", "cumbre-base", "cumbre-oferta", "cumbre-meses"]) {
      const medido = ratioContraste(color("oscuro", "foreground"), color("claro", estrato));
      expect(medido, estrato).toBeGreaterThanOrEqual(AA_TEXTO);
    }
  });

  // El río de Oportunidades: encima va la tinta del tema oscuro, y `sol` solo en las capas hondas.
  it.each([
    ["foreground", "rio-1"],
    ["foreground", "rio-3"],
    ["sol", "rio-3"],
    ["sol", "rio-5"],
  ])("--%s del tema oscuro pasa 4,5:1 sobre --%s", (token, superficie) => {
    const tinta = TEMAS.oscuro.get(token) ?? color("claro", token);
    expect(ratioContraste(tinta, color("claro", superficie))).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  // El mapa de Competencia (`competencia/_lib/preguntas.ts`): tinta de marco en los países claros.
  it.each(["cumbre-media", "territorio", "territorio-cae"])("--rail pasa 4,5:1 sobre --%s", (pais) => {
    expect(ratioContraste(color("claro", "rail"), color("claro", pais))).toBeGreaterThanOrEqual(AA_TEXTO);
  });
  it("--rail-muted pasa 4,5:1 sobre --rio-5, el país sin datos", () => {
    expect(ratioContraste(color("claro", "rail-muted"), color("claro", "rio-5"))).toBeGreaterThanOrEqual(AA_TEXTO);
  });

  it.each(["cota-hot", "cota-warm", "cota-cold", "cota-skip"])(
    "--%s-foreground pasa 4,5:1 sobre su cota en los dos temas",
    (cota) => {
      // Lo que el oscuro no redefine se hereda de `:root`.
      const de = (tema: Tema, token: string) => TEMAS[tema].get(token) ?? color("claro", token);
      for (const tema of ["claro", "oscuro"] as const) {
        const medido = ratioContraste(de(tema, `${cota}-foreground`), de(tema, cota));
        expect(medido, `tema ${tema}`).toBeGreaterThanOrEqual(AA_TEXTO);
      }
    },
  );
});
