import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  diaISO,
  EMPTY,
  foldText,
  formatCompactCurrency,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatDiaCorto,
  formatDiaSemana,
  formatDiaYHora,
  formatHoraMinuto,
  formatMonth,
  formatNumber,
  formatPercent,
  formatRelativeHours,
  formatRelativeTime,
  formatTime,
  truncate,
} from "@/lib/utils";
import { comprobar, textoUnicode } from "@/test/propiedades";

/**
 * `utils.test.ts` fija el formato («12,5%», «1,2 M €»); aquí, que **ningún** valor
 * de la API hace lanzar a un formateador ni deja un `NaN` o un `Invalid Date`.
 */

/** Lo que nunca debe leerse en una celda. */
const BASURA = /NaN|undefined|null|Invalid|Infinity|∞/;

const NUMERO_FINITO = fc.oneof(
  fc.integer(),
  fc.double({ noNaN: true, noDefaultInfinity: true }),
  // Los importes reales: hasta miles de millones, con céntimos.
  fc.double({ min: -1e10, max: 1e10, noNaN: true }),
);
const FECHA_VALIDA = fc.date({ noInvalidDate: true });
/** Fechas del dominio: de la primera licitación electrónica a bastante después de hoy. */
const FECHA_DEL_DOMINIO = fc.date({ min: new Date("2000-01-01"), max: new Date("2099-12-31"), noInvalidDate: true });

describe("formateadores numéricos · con cualquier número finito", () => {
  it("ninguno lanza ni deja basura en el texto", async () => {
    await comprobar(
      fc.property(NUMERO_FINITO, fc.integer({ min: 0, max: 4 }), (valor, decimales) => {
        const textos = [
          formatCurrency(valor),
          formatCompactCurrency(valor),
          formatNumber(valor),
          formatNumber(valor, "es-ES", { agruparSiempre: true }),
          formatPercent(valor, decimales),
          formatRelativeHours(valor),
        ];
        for (const texto of textos) {
          expect(texto).not.toBe("");
          expect(texto).not.toBe(EMPTY);
          expect(texto).not.toMatch(BASURA);
        }
      }),
      // Seis formateadores de `Intl` por caso: es la propiedad cara del bloque.
      { numRuns: 100 },
    );
  });

  it("formatCurrency lleva el símbolo del euro y ningún decimal", async () => {
    await comprobar(
      fc.property(fc.double({ min: -1e12, max: 1e12, noNaN: true }), (valor) => {
        const texto = formatCurrency(valor);
        expect(texto.endsWith("€")).toBe(true);
        expect(texto).not.toContain(",");
      }),
    );
  });

  it("formatCompactCurrency escribe «mil M €» desde mil millones, frontera incluida", async () => {
    await comprobar(
      fc.property(fc.double({ min: 1e9, max: 1e15, noNaN: true }), fc.boolean(), (valor, negativo) => {
        expect(formatCompactCurrency(negativo ? -valor : valor)).toMatch(/ mil M €$/);
      }),
      { examples: [false, true].map((negativo) => [1e9, negativo]) },
    );
  });

  it("formatCompactCurrency sólo reescribe a «mil M €» los euros en español", async () => {
    await comprobar(
      fc.property(
        fc.double({ min: 1e9, max: 1e15, noNaN: true }),
        fc.constantFrom(["en-US", "EUR"], ["de-DE", "EUR"], ["es-ES", "USD"], ["en-US", "USD"]),
        (valor, [locale, moneda]) => {
          const texto = formatCompactCurrency(valor, locale, moneda);
          // `es` con otra moneda puede decir «mil M US$» (lo hace CLDR desde 10¹⁰), nunca «€».
          if (moneda !== "EUR") expect(texto).not.toContain("€");
          if (!locale.startsWith("es")) expect(texto).not.toContain("mil");
        },
      ),
    );
  });

  it("formatNumber sólo añade puntos de millar: quitándolos queda el mismo entero", async () => {
    await comprobar(
      fc.property(fc.maxSafeInteger(), fc.boolean(), (entero, agruparSiempre) => {
        const texto = formatNumber(entero, "es-ES", { agruparSiempre });
        expect(texto.replaceAll(".", "")).toBe(String(entero));
      }),
    );
  });

  it("agruparSiempre sólo cambia los números de cuatro cifras", async () => {
    // Es el motivo de la opción: `es-ES` no agrupa «1038» y sí «10.380».
    await comprobar(
      fc.property(fc.oneof(fc.integer({ min: -200_000, max: 200_000 }), fc.maxSafeInteger()), (entero) => {
        const normal = formatNumber(entero);
        const agrupado = formatNumber(entero, "es-ES", { agruparSiempre: true });
        const cuatroCifras = Math.abs(entero) >= 1000 && Math.abs(entero) <= 9999;

        expect(agrupado !== normal).toBe(cuatroCifras);
      }),
    );
  });

  it("formatPercent redondea a los decimales pedidos y no se aleja del valor", async () => {
    await comprobar(
      fc.property(
        fc.double({ min: -1e6, max: 1e6, noNaN: true }),
        fc.integer({ min: 0, max: 4 }),
        (valor, decimales) => {
          const texto = formatPercent(valor, decimales);

          expect(texto).toMatch(decimales === 0 ? /^-?\d+%$/ : new RegExp(`^-?\\d+,\\d{${decimales}}%$`));
          const leido = Number(texto.slice(0, -1).replace(",", "."));
          // Medio paso del último decimal, más el error de coma flotante.
          expect(Math.abs(leido - valor)).toBeLessThanOrEqual(0.5 * 10 ** -decimales + 1e-9);
        },
      ),
    );
  });
});

describe("formateadores numéricos · sin dato", () => {
  // El `NaN` no llega de la API: lo fabrica un porcentaje con el total a cero.
  it.each([null, undefined, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY])(
    "%s se pinta como la raya, en todos",
    (valor) => {
      for (const formatear of [
        formatCurrency,
        formatCompactCurrency,
        formatNumber,
        formatPercent,
        formatRelativeHours,
      ]) {
        expect(formatear(valor), formatear.name).toBe(EMPTY);
      }
    },
  );
});

describe("diaISO · con cualquier instante", () => {
  it("cuenta en la zona que se le pide, no en la del proceso", async () => {
    // Las `Etc/GMT±N` tienen desfase fijo (y el signo al revés: `Etc/GMT-14` es
    // UTC+14): el día esperado es el UTC del instante desplazado.
    await comprobar(
      fc.property(
        fc.integer({ min: Date.UTC(2000, 0, 1), max: Date.UTC(2099, 11, 31) }),
        fc.integer({ min: -12, max: 14 }),
        (instante, horas) => {
          const zona = `Etc/GMT${horas > 0 ? "-" : "+"}${Math.abs(horas)}`;
          const esperado = new Date(instante + horas * 3_600_000).toISOString().slice(0, 10);
          expect(diaISO(instante, zona)).toBe(esperado);
        },
      ),
    );
  });
});

describe("formateadores de fecha", () => {
  it("con una fecha válida, ninguno lanza ni deja basura en el texto", async () => {
    await comprobar(
      fc.property(FECHA_VALIDA, (fecha) => {
        const textos = [
          formatDate(fecha),
          formatDate(fecha, "es-ES", "Europe/Madrid"),
          formatDate(fecha.toISOString()),
          formatDateTime(fecha),
          formatDateTime(fecha.toISOString()),
          formatDiaYHora(fecha),
          formatTime(fecha),
          formatHoraMinuto(fecha),
          formatDiaSemana(fecha),
          formatDiaCorto(fecha),
          formatRelativeTime(fecha),
        ];
        for (const texto of textos) {
          expect(texto).not.toBe("");
          expect(texto).not.toBe(EMPTY);
          expect(texto).not.toMatch(BASURA);
        }
      }),
      // Once formateos de fecha por caso, cada uno con su `Intl` nuevo.
      { numRuns: 40 },
    );
  });

  it("con un texto cualquiera, ninguno lanza ni se inventa una fecha inválida", async () => {
    // Lo que no se entiende como fecha vuelve tal cual o como raya; lo que no
    // puede salir es el «Invalid Date» del motor.
    await comprobar(
      fc.property(textoUnicode({ maxLength: 20 }), (texto) => {
        fc.pre(!BASURA.test(texto));
        const textos = [
          formatDate(texto),
          formatDateTime(texto),
          formatDiaYHora(texto),
          formatTime(texto),
          formatHoraMinuto(texto),
          formatRelativeTime(texto),
          formatMonth(texto),
          formatMonth(texto, true),
        ];
        for (const salida of textos) {
          expect(typeof salida).toBe("string");
          expect(salida).not.toMatch(BASURA);
        }
      }),
    );
  });

  it("formatDate acepta el formato heredado DD/MM/AAAA y da lo mismo que con ISO", async () => {
    await comprobar(
      fc.property(FECHA_DEL_DOMINIO, fc.constantFrom("/", "-"), (fecha, separador) => {
        const [año, mes, dia] = fecha.toISOString().slice(0, 10).split("-");
        const heredado = [dia, mes, año].join(separador);

        expect(formatDate(heredado)).toBe(formatDate(`${año}-${mes}-${dia}`));
      }),
    );
  });

  it.each([
    formatDate,
    formatDateTime,
    formatDiaYHora,
    formatTime,
    formatHoraMinuto,
    formatRelativeTime,
    formatDiaSemana,
    formatDiaCorto,
  ])("$name con un Date inválido devuelve la raya", (formatear) => {
    expect(formatear(new Date(Number.NaN))).toBe(EMPTY);
  });

  it("formatDate deja crudo el texto que no es una fecha", () => {
    expect(formatDate("pendiente de fecha")).toBe("pendiente de fecha");
  });
});

describe("formatMonth", () => {
  const AÑO = fc.integer({ min: 1900, max: 2100 });
  const MES = fc.integer({ min: 1, max: 12 });
  const clave = (año: number, mes: number) => `${año}-${String(mes).padStart(2, "0")}`;

  it("la etiqueta depende sólo del mes, y no lleva el punto de la abreviatura", async () => {
    await comprobar(
      fc.property(AÑO, AÑO, MES, (año, otroAño, mes) => {
        const etiqueta = formatMonth(clave(año, mes));

        expect(etiqueta).toBe(formatMonth(clave(otroAño, mes)));
        expect(etiqueta).toMatch(/^\p{L}{3,4}$/u);
      }),
    );
  });

  it("con año, es la misma etiqueta seguida del año", async () => {
    await comprobar(
      fc.property(AÑO, MES, (año, mes) => {
        expect(formatMonth(clave(año, mes), true)).toBe(`${formatMonth(clave(año, mes))} ${año}`);
      }),
    );
  });

  it("doce meses dan doce etiquetas distintas", () => {
    const etiquetas = Array.from({ length: 12 }, (_, indice) => formatMonth(clave(2026, indice + 1)));
    expect(new Set(etiquetas).size).toBe(12);
  });
});

describe("truncate", () => {
  it("nunca pasa del máximo (más la elipsis) y conserva el principio", async () => {
    await comprobar(
      fc.property(textoUnicode({ maxLength: 60 }), fc.integer({ min: 0, max: 80 }), (texto, max) => {
        const corto = truncate(texto, max);

        expect(corto.length).toBeLessThanOrEqual(max + 1);
        if (texto.length <= max) {
          expect(corto).toBe(texto);
        } else {
          // El principio del texto y la elipsis. Se queda una unidad por debajo
          // del máximo sólo cuando cortar en él partiría un carácter en dos.
          const cuerpo = corto.slice(0, -1);
          expect(corto.endsWith("…")).toBe(true);
          expect(texto.startsWith(cuerpo)).toBe(true);
          expect(max - cuerpo.length).toBeLessThanOrEqual(1);
        }
      }),
    );
  });

  it("truncar lo ya truncado no vuelve a recortar", async () => {
    await comprobar(
      fc.property(textoUnicode({ maxLength: 60 }), fc.integer({ min: 0, max: 80 }), (texto, max) => {
        const corto = truncate(texto, max);
        expect(truncate(corto, max)).toBe(corto);
      }),
    );
  });

  it("no parte un carácter por la mitad: un emoji ocupa dos unidades UTF-16", async () => {
    expect(truncate("😀😀", 1)).toBe("…");
    expect(truncate("😀😀", 3)).toBe("😀…");
    await comprobar(
      fc.property(textoUnicode({ maxLength: 12 }), fc.integer({ min: 0, max: 12 }), (texto, max) => {
        fc.pre(texto.isWellFormed());
        expect(truncate(texto, max).isWellFormed()).toBe(true);
      }),
    );
  });
});

describe("foldText", () => {
  /** El alfabeto con el que se escribe y se busca en la aplicación. */
  const TEXTO_CASTELLANO = fc.stringMatching(/^[a-zñçáéíóúüàèòïA-ZÑÇÁÉÍÓÚÜ0-9 .,/-]{0,30}$/);

  it("plegar dos veces es lo mismo que plegar una", async () => {
    await comprobar(
      fc.property(textoUnicode({ maxLength: 30 }), (texto) => {
        const plegado = foldText(texto);
        expect(foldText(plegado)).toBe(plegado);
      }),
    );
  });

  it("no distingue cómo está codificado el acento (NFC o NFD)", async () => {
    // El mismo «á» puede llegar compuesto (teclado de Windows, la API) o
    // descompuesto (macOS, texto pegado de un PDF): la búsqueda no debe notarlo.
    await comprobar(
      fc.property(textoUnicode({ maxLength: 30 }), (texto) => {
        expect(foldText(texto.normalize("NFC"))).toBe(foldText(texto.normalize("NFD")));
      }),
    );
  });

  it("no distingue mayúsculas ni acentos en castellano", async () => {
    await comprobar(
      fc.property(TEXTO_CASTELLANO, (texto) => {
        const plegado = foldText(texto);

        expect(foldText(texto.toUpperCase())).toBe(plegado);
        expect(foldText(texto.toLowerCase())).toBe(plegado);
        expect(plegado).toMatch(/^[a-z0-9 .,/-]*$/);
      }),
    );
  });
});
