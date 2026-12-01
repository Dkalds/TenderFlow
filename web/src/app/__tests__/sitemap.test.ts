import { beforeEach, describe, expect, it, vi } from "vitest";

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

async function urlsDelFichero0(): Promise<string[]> {
  return (await sitemap({ id: Promise.resolve("0") })).map((entrada) => entrada.url);
}

describe("sitemap, fichero 0", () => {
  beforeEach(() => vi.clearAllMocks());

  it("anuncia la página de cada órgano, también la de uno con un solo anuncio", async () => {
    vi.mocked(obtenerHubs).mockResolvedValue({
      ccaa: [],
      cpv: [],
      organo: [{ slug: "consejeria-de-sanidad", nombre: "Consejería de Sanidad", total: 14 }],
      organo_slugs: ["consejeria-de-sanidad", "ayuntamiento-de-sepulveda"],
    });

    const urls = await urlsDelFichero0();

    expect(urls).toContain(`${SITE_URL}/licitaciones/organo/consejeria-de-sanidad`);
    expect(urls).toContain(`${SITE_URL}/licitaciones/organo/ayuntamiento-de-sepulveda`);
    expect(urls).toContain(`${SITE_URL}/licitaciones/organo`);
  });

  it("sin órganos de más de diez anuncios no anuncia el índice, que sería un 404", async () => {
    vi.mocked(obtenerHubs).mockResolvedValue({
      ccaa: [],
      cpv: [],
      organo: [],
      organo_slugs: ["ayuntamiento-de-sepulveda"],
    });

    const urls = await urlsDelFichero0();

    expect(urls).toContain(`${SITE_URL}/licitaciones/organo/ayuntamiento-de-sepulveda`);
    expect(urls).not.toContain(`${SITE_URL}/licitaciones/organo`);
  });
});
