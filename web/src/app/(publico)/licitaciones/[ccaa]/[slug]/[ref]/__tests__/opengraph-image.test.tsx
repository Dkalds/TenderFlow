// @vitest-environment node
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/publico-api", () => ({ obtenerLicitacion: vi.fn() }));
vi.mock("next/og", () => ({
  ImageResponse: class extends Response {
    constructor() {
      super("png", { headers: { "Content-Type": "image/png" } });
    }
  },
}));

const { obtenerLicitacion } = await import("@/lib/publico-api");
const imagen = await import("../opengraph-image");

const pedir = () => imagen.default({ params: Promise.resolve({ ref: "abc123" }) });

describe("imagen Open Graph de la ficha", () => {
  it("se guarda tras la primera visita, como la ficha", async () => {
    // Sin esta lista Next la trata como dinámica y la dibuja en cada petición.
    expect(await imagen.generateStaticParams()).toEqual([]);
    expect(imagen.revalidate).toBe(3600);
  });

  it("dibuja el anuncio", async () => {
    vi.mocked(obtenerLicitacion).mockResolvedValue({
      ref: "abc123",
      titulo: "Redes",
      expediente: "EXP/1",
      fuente: "placsp",
    });
    expect((await pedir()).status).toBe(200);
  });

  it("sin anuncio es un 404 que caduca: el expediente puede publicarse después", async () => {
    vi.mocked(obtenerLicitacion).mockResolvedValue(null);
    const respuesta = await pedir();
    expect(respuesta.status).toBe(404);
    expect(respuesta.headers.get("Cache-Control")).toBe("public, max-age=0, s-maxage=3600");
  });

  it("si la API no contesta falla, y no guarda una imagen de relleno", async () => {
    vi.mocked(obtenerLicitacion).mockRejectedValue(new Error("sin respuesta"));
    await expect(pedir()).rejects.toThrow("sin respuesta");
  });
});
