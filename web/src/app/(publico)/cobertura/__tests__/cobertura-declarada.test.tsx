import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

/**
 * El bloque de fuentes pinta lo que la API declara, y nada más: ni una lista
 * escrita a mano (por eso el inventario es inventado), ni una tabla vacía, ni
 * un total, que parecería una cuota de mercado (`docs/regional-source-coverage.md`).
 */
vi.mock("../_lib/cobertura-api", () => ({ obtenerCobertura: vi.fn() }));

const { obtenerCobertura } = await import("../_lib/cobertura-api");
const { CoberturaDeclarada } = await import("../_components/cobertura-declarada");

const COBERTURA = {
  fuentes: [
    {
      source_id: "fuente_viva",
      nombre: "Fuente viva",
      estado: "activa",
      alcance: "Universo declarado de la fuente viva.",
      max_lag_hours: 36,
    },
    {
      source_id: "fuente_apagable",
      nombre: "Fuente apagable",
      estado: "opcional",
      alcance: "Universo declarado de la fuente apagable.",
      max_lag_hours: 168,
    },
  ],
  fuera_de_alcance: [
    {
      ambito: "Ámbito excluido",
      motivo: "Motivo por el que no se ingiere.",
      decision: "D16",
      desde: "2026-09-06",
    },
  ],
  via_de_entrada: "Se abre un conector a petición escrita.",
} satisfies Awaited<ReturnType<typeof obtenerCobertura>>;

describe("CoberturaDeclarada", () => {
  it("pinta cada fuente y cada exclusión que declara la API, y nada que no declare", async () => {
    vi.mocked(obtenerCobertura).mockResolvedValue(COBERTURA);
    const { container } = render(await CoberturaDeclarada());

    for (const texto of [
      "Fuente viva",
      "Universo declarado de la fuente viva.",
      "fuente_viva",
      "Fuente apagable",
      "Ámbito excluido",
      "Motivo por el que no se ingiere.",
      "Se abre un conector a petición escrita.",
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    // En la etiqueta de la fila y en la leyenda.
    expect(screen.getAllByText("Activa")).toHaveLength(2);
    expect(screen.getAllByText("Opcional")).toHaveLength(2);
    // El formato humano lo decide `formatDate`: afirmarlo ataría el test al ICU.
    expect(document.querySelector('time[datetime="2026-09-06"]')).not.toBeNull();

    expect(container).not.toHaveTextContent(/PLACSP|Euskadi/);
    expect(container).not.toHaveTextContent(/\d+([.,]\d+)?\s*%/);
    // La glosa de un estado que ninguna fuente tiene.
    expect(screen.queryByText(/ni se ingiere ni se vigila/)).toBeNull();
  });

  it("a una fuente retirada no le declara un margen de frescura", async () => {
    const retirada = { ...COBERTURA.fuentes[0], estado: "fuera_de_alcance" as const };
    vi.mocked(obtenerCobertura).mockResolvedValue({ ...COBERTURA, fuentes: [retirada, COBERTURA.fuentes[1]] });
    render(await CoberturaDeclarada());

    expect(screen.getAllByText("Fuera de alcance")).toHaveLength(2);
    expect(screen.queryByText(/36/)).toBeNull();
    expect(screen.getByText(/168/)).toBeInTheDocument();
  });

  it("dice que falta el inventario en vez de pintar una lista vacía", async () => {
    vi.mocked(obtenerCobertura).mockResolvedValue(null);
    render(await CoberturaDeclarada());

    expect(screen.getByText(/no se pudo leer/)).toBeInTheDocument();
    expect(screen.queryByRole("listitem")).toBeNull();
  });
});
