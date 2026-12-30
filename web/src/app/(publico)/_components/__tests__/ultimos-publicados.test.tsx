import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("@/lib/publico-api", () => ({ listarLicitaciones: vi.fn() }));

const { listarLicitaciones } = await import("@/lib/publico-api");
const { UltimosPublicados } = await import("../ultimos-publicados");

type Licitacion = Awaited<ReturnType<typeof listarLicitaciones>>["items"][number];

function conAnuncios(...extras: Partial<Licitacion>[]) {
  const items = extras.map((extra) => ({
    ref: "REF-1",
    titulo: "Servicios de mantenimiento SAP",
    organo_contratacion: "Junta de Andalucía",
    importe: 1200000,
    ccaa: "Andalucía",
    estado: "PUB",
    fecha_publicacion: "2026-09-01",
    fecha_limite: "2026-12-31",
    ...extra,
  })) as Licitacion[];
  vi.mocked(listarLicitaciones).mockResolvedValue({ items, total: items.length });
}

describe("UltimosPublicados", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("pide cinco y los pinta en el orden en que llegan, cada uno con su órgano y el enlace a su ficha", async () => {
    // El orden lo pone el backend (ADR-014): aquí el primero es el más antiguo.
    conAnuncios({ fecha_publicacion: "2026-08-01" }, { ref: "REF-2", titulo: "Licencias Microsoft 365" });

    render(await UltimosPublicados());

    expect(listarLicitaciones).toHaveBeenCalledWith({ limit: 5 });
    const [primero, segundo] = screen.getAllByRole("link");
    expect(primero).toHaveTextContent(/Servicios de mantenimiento SAP.*Junta de Andalucía/);
    expect(primero).toHaveAttribute("href", "/licitaciones/andalucia/servicios-de-mantenimiento-sap/REF-1");
    expect(segundo).toHaveTextContent(/Licencias Microsoft 365.*Junta de Andalucía/);
  });

  it("no pinta nada cuando la API no devuelve anuncios", async () => {
    // El camino sin datos avisa por consola a propósito.
    vi.spyOn(console, "warn").mockImplementation(() => {});
    conAnuncios();
    expect(await UltimosPublicados()).toBeNull();
  });

  it("no inventa la fecha del más reciente si el anuncio no la trae", async () => {
    conAnuncios({ fecha_publicacion: null });
    render(await UltimosPublicados());
    expect(screen.queryByText(/El más reciente/)).not.toBeInTheDocument();
  });

  it("marca como cerrado el plazo vencido, en vez de anunciarlo como abierto", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2027-01-15T10:00:00Z"));
    conAnuncios({ fecha_limite: "2026-12-31" });
    render(await UltimosPublicados());
    expect(screen.getByText(/Cerrado el/)).toBeInTheDocument();
  });
});
