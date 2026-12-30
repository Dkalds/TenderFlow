import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { CONTENIDO } from "../../_content/landing";

/** La honestidad de la franja (ADR-014): ni ceros, ni recuentos del cliente, ni fechas inventadas. */
vi.mock("@/lib/publico-api", () => ({ obtenerResumenPublico: vi.fn(), obtenerHubs: vi.fn() }));

const { obtenerResumenPublico, obtenerHubs } = await import("@/lib/publico-api");
const { FranjaDatos } = await import("../franja-datos");

function conDatos(total: number, ccaa: number, cpv: number, actualizado?: string) {
  vi.mocked(obtenerResumenPublico).mockResolvedValue({ total, actualizado });
  vi.mocked(obtenerHubs).mockResolvedValue({
    ccaa: Array.from({ length: ccaa }, (_, i) => ({ slug: `c${i}`, nombre: `CCAA ${i}`, total: 10 })),
    cpv: Array.from({ length: cpv }, (_, i) => ({ codigo: `${i}`, nombre: `CPV ${i}`, total: 10 })),
  } as Awaited<ReturnType<typeof obtenerHubs>>);
}

describe("FranjaDatos", () => {
  it("muestra las tres cifras tal cual las da la API, en es-ES, y sin fecha si no la da", async () => {
    conDatos(12345, 17, 42);

    render(await FranjaDatos());

    for (const cifra of ["12.345", "17", "42"]) expect(screen.getByText(cifra)).toBeInTheDocument();
    expect(screen.queryByText(/Último expediente incorporado/)).not.toBeInTheDocument();
  });

  it("pone delante los concursos en plazo y dice que el total cuenta los cerrados", async () => {
    conDatos(114236, 17, 42);
    const hubs = await obtenerHubs();
    vi.mocked(obtenerHubs).mockResolvedValue({ ...hubs, en_plazo: 740 });

    render(await FranjaDatos());

    const etiquetas = screen.getAllByRole("term").map((dt) => dt.textContent);
    expect(etiquetas.slice(0, 2)).toEqual([CONTENIDO.franjaEnPlazo, CONTENIDO.franjaExpedientes]);
    expect(screen.getAllByRole("definition")[0]).toHaveTextContent("740");
  });

  it.each([
    ["total", 0, 17, 42],
    ["hubs que citar", 12345, 0, 0],
  ])("sin %s no pinta nada, y avisa por consola", async (_caso, total, ccaa, cpv) => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    conDatos(total, ccaa, cpv);

    expect(await FranjaDatos()).toBeNull();
    expect(console.warn).toHaveBeenCalled();
  });

  it("publica la fecha del último expediente con su marca legible por máquina", async () => {
    conDatos(500, 3, 7, "2026-08-14T06:00:00+00:00");

    render(await FranjaDatos());

    const fecha = screen.getByText(/14 ago 2026/);
    expect(fecha.tagName).toBe("TIME");
    expect(fecha).toHaveAttribute("dateTime", "2026-08-14T06:00:00+00:00");
  });
});
