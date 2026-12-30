import * as fc from "fast-check";
import { describe, expect, it } from "vitest";
import {
  type FilterValues,
  type SearchParamsServidor,
  filterParamsFromSearch,
  filtersToParams,
} from "@/lib/filter-params";
import { comprobar, textoUnicode } from "@/test/propiedades";

/**
 * El ámbito viaja como query string: se escribe en la URL, se comparte, se
 * recarga y se vuelve a leer —en el navegador y, para el prefetch, en el
 * servidor—. `filter-params.test.tsx` fija la paridad con el hook sobre URLs
 * escritas a mano; aquí, para cualquier ámbito, lo que se escribe es lo que se lee.
 */

/** Las claves que `filtersToParams` puede emitir. */
const CLAVES_API = [
  "q",
  "fecha_desde",
  "fecha_hasta",
  "estado",
  "ccaa",
  "tecnologia",
  "importe_min",
  "solo_abiertas",
  "procedimiento",
  "provincia",
  "importe_max",
] as const;

/** Un valor de lista: no vacío y sin coma, que es el separador en la URL. */
const VALOR_DE_LISTA = textoUnicode({ minLength: 1, maxLength: 12 }).filter((texto) => !texto.includes(","));
const LISTA = fc.array(VALOR_DE_LISTA, { maxLength: 4 });
const FECHA = fc.option(
  fc
    .date({ min: new Date("2000-01-01"), max: new Date("2099-12-31"), noInvalidDate: true })
    .map((fecha) => fecha.toISOString().slice(0, 10)),
  { nil: null },
);
// Cualquier importe que la API acepta: también decimales, 5e-324 y 1e21 tienen
// que sobrevivir a String() → Number(). Los que no acepta los ignora la lectura.
const IMPORTE = fc.option(fc.oneof(fc.nat(), fc.double({ min: 0, noNaN: true, noDefaultInfinity: true })), {
  nil: null,
});

const AMBITO: fc.Arbitrary<FilterValues> = fc.record({
  q: textoUnicode({ maxLength: 30 }),
  rango: fc.record({ desde: FECHA, hasta: FECHA }),
  estados: LISTA,
  ccaas: LISTA,
  tecnologias: LISTA,
  importeMin: IMPORTE,
  soloAbiertas: fc.boolean(),
  procedimientos: LISTA,
  provincias: LISTA,
  importeMax: IMPORTE,
});

/** Una query cualquiera: claves del ámbito y ajenas, repetidas, vacías o con basura. */
const VALOR_CRUDO = fc.oneof(
  textoUnicode({ maxLength: 12 }),
  fc.constantFrom("", "true", "false", "0", "150000", "1e3", " 7 ", "abc", ",", "a,,b", "PUB,ADJ"),
);
const QUERY_CRUDA = fc.array(
  fc.tuple(fc.constantFrom(...CLAVES_API, "vista", "p"), fc.array(VALOR_CRUDO, { minLength: 1, maxLength: 3 })),
  { maxLength: 8 },
);

function comoUrl(pares: [string, string[]][]): URLSearchParams {
  const params = new URLSearchParams();
  for (const [clave, valores] of pares) for (const valor of valores) params.append(clave, valor);
  return params;
}

/** Lo que Next entrega en `searchParams` a una página de servidor para esa misma URL. */
function comoLoEntregaNext(params: URLSearchParams): SearchParamsServidor {
  const servidor: SearchParamsServidor = {};
  for (const clave of new Set(params.keys())) {
    const valores = params.getAll(clave);
    servidor[clave] = valores.length === 1 ? valores[0] : valores;
  }
  return servidor;
}

/** Una clave ajena o un valor vacío serían un filtro que la API no conoce. */
function esperarParametrosDeLaApi(params: Record<string, string>): void {
  for (const [clave, valor] of Object.entries(params)) {
    expect(CLAVES_API).toContain(clave);
    expect(valor).not.toBe("");
  }
}

it("un ámbito escrito en la URL se vuelve a leer idéntico", async () => {
  await comprobar(
    fc.property(AMBITO, (ambito) => {
      const escrito = filtersToParams(ambito);
      esperarParametrosDeLaApi(escrito);
      // Por la barra de direcciones de verdad: serializado a texto y vuelto a parsear.
      const enLaBarra = new URLSearchParams(new URLSearchParams(escrito).toString());

      expect(filterParamsFromSearch(enLaBarra)).toEqual(escrito);
    }),
  );
});

describe("filterParamsFromSearch · con cualquier query", () => {
  it("el servidor y el navegador leen lo mismo de la misma URL", async () => {
    // Es la condición del prefetch: si las dos lecturas divergen, la clave
    // hidratada no es la que pide el cliente y la consulta se paga dos veces.
    await comprobar(
      fc.property(QUERY_CRUDA, (pares) => {
        const url = comoUrl(pares);
        expect(filterParamsFromSearch(comoLoEntregaNext(url))).toEqual(filterParamsFromSearch(url));
      }),
    );
  });

  it("releer lo ya leído no cambia nada, y nunca sale una clave ajena ni un valor vacío", async () => {
    // Si no fuese idempotente, navegar con el ámbito a cuestas lo iría
    // deformando un poco en cada salto.
    await comprobar(
      fc.property(QUERY_CRUDA, (pares) => {
        const leido = filterParamsFromSearch(comoUrl(pares));
        esperarParametrosDeLaApi(leido);
        expect(filterParamsFromSearch(leido)).toEqual(leido);
      }),
    );
  });

  it("con la clave repetida gana el primer valor, como en nuqs", async () => {
    await comprobar(
      fc.property(VALOR_DE_LISTA, VALOR_DE_LISTA, (primero, segundo) => {
        const url = comoUrl([["ccaa", [primero, segundo]]]);
        expect(filterParamsFromSearch(url)).toEqual({ ccaa: primero });
      }),
    );
  });

  // Con otra cosa la API responde 422 y todos los paneles quedan en error.
  it("con cualquier texto, el importe que sale es un número que la API acepta", async () => {
    await comprobar(
      fc.property(textoUnicode({ maxLength: 12 }), (texto) => {
        const leido = filterParamsFromSearch(new URLSearchParams({ importe_min: texto }));
        if ("importe_min" in leido) {
          const importe = Number(leido.importe_min);
          expect(Number.isFinite(importe) && importe >= 0).toBe(true);
        }
      }),
    );
  });
});
