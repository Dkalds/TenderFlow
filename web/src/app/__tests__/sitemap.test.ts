import { expect, it, vi } from "vitest";

/**
 * Fichero 0 del sitemap: los órganos. Anuncia toda página de órgano
 * (`organo_slugs`), también la de uno con un solo anuncio, mientras el índice
 * `/licitaciones/organo` solo existe si tiene órganos de más de diez anuncios.
 */
vi.mock("@/lib/publico-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/publico-api")>()),
  obtenerHubs: vi.fn(),
}));

const { obtenerHubs } = await import("@/lib/publico-api");
const { SITE_URL } = await import("@/lib/site");
const sitemap = (await import("../sitemap")).default;

const SANIDAD = { slug: "consejeria-de-sanidad", nombre: "Consejería de Sanidad", total: 14 };

it.each([
  ["con índice", [SANIDAD], [SANIDAD.slug, "ayuntamiento-de-sepulveda"], true],
  ["sin él si nadie pasa de diez anuncios: sería un 404", [], ["ayuntamiento-de-sepulveda"], false],
])("anuncia la página de cada órgano, %s", async (_caso, organo, organo_slugs, conIndice) => {
  vi.mocked(obtenerHubs).mockResolvedValue({ ccaa: [], cpv: [], organo, organo_slugs });

  const urls = (await sitemap({ id: Promise.resolve("0") })).map((entrada) => entrada.url);

  const indice = `${SITE_URL}/licitaciones/organo`;
  expect(urls).toEqual(expect.arrayContaining(organo_slugs.map((slug) => `${indice}/${slug}`)));
  expect(urls.includes(indice)).toBe(conIndice);
});
