import { afterEach, describe, expect, it, vi } from "vitest";

/** `SITE_URL` se resuelve **en el import**: cada caso necesita su propio módulo recién evaluado. */
async function importarSite(explicita?: string, vercel?: string) {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_SITE_URL", explicita);
  vi.stubEnv("VERCEL_PROJECT_PRODUCTION_URL", vercel);
  return import("../site");
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("SITE_URL", () => {
  it.each([
    [
      "prefiere NEXT_PUBLIC_SITE_URL sobre la variable de Vercel",
      "https://tenderflow.es",
      "tenderflow.vercel.app",
      "https://tenderflow.es",
    ],
    // Con la barra, los canonical saldrían como "https://tenderflow.es//cpv".
    ["quita la barra final del override explícito", "https://tenderflow.es/", undefined, "https://tenderflow.es"],
    ["usa el dominio de producción de Vercel", undefined, "tenderflow.vercel.app", "https://tenderflow.vercel.app"],
    ["cae en localhost cuando no hay ninguna de las dos", undefined, undefined, "http://localhost:3000"],
  ])("%s", async (_caso, explicita, vercel, esperada) => {
    expect((await importarSite(explicita, vercel)).SITE_URL).toBe(esperada);
  });
});

describe("identidad compartida", () => {
  it("mantiene la descripción dentro de lo que Google muestra sin truncar", async () => {
    const { SITE_DESCRIPTION, SITE_NAME } = await importarSite();

    expect(SITE_NAME).toBe("TenderFlow");
    expect(SITE_DESCRIPTION.length).toBeGreaterThan(100);
    expect(SITE_DESCRIPTION.length).toBeLessThanOrEqual(170);
  });

  it("las tarjetas sociales llevan la imagen con las medidas que piden los unfurlers", async () => {
    const { OG_IMAGE_COMPARTIDA, TWITTER_COMPARTIDO } = await importarSite();

    // Relativa a propósito: `metadataBase` la absolutiza al dominio de cada despliegue.
    expect(OG_IMAGE_COMPARTIDA.images).toEqual([
      expect.objectContaining({ url: "/opengraph-image", width: 1200, height: 630 }),
    ]);
    expect(TWITTER_COMPARTIDO).toEqual({ card: "summary_large_image" });
  });
});
