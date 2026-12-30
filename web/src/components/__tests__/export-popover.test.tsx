import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

vi.mock("@/lib/filters", () => ({ useFilterParams: () => ({ q: "obras", estado: "" }) }));
vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import { toast } from "@/lib/toast";
import { ExportPopover } from "@/components/export-popover";

/** Radix abre con `pointerdown`, no con un `click` sintético, y solo entonces monta las opciones. */
function exportar(formato: "CSV" | "Excel", props?: React.ComponentProps<typeof ExportPopover>) {
  render(<ExportPopover {...props} />);
  fireEvent.pointerDown(screen.getByText("Exportar"), { button: 0, pointerId: 1, pointerType: "mouse" });
  fireEvent.click(screen.getByText(`Exportar ${formato}`));
}

let fetchMock: ReturnType<typeof vi.fn>;
const parametros = () => new URLSearchParams(String(fetchMock.mock.calls[0][0]).split("?")[1]);

beforeEach(() => {
  vi.mocked(toast.error).mockReset();

  // jsdom no implementa la Object URL API que usa la entrega del fichero.
  URL.createObjectURL = () => "blob:mock/0";
  URL.revokeObjectURL = () => {};
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

  fetchMock = vi.fn().mockResolvedValue(
    new Response("col\n1\n", {
      status: 200,
      headers: { "Content-Disposition": 'attachment; filename="licitaciones_20260828.csv"' },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ExportPopover", () => {
  it("triggers a download with format + non-empty filter params on CSV", async () => {
    exportar("CSV", { extraParams: { scope: "all" } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const params = parametros();
    expect(params.get("format")).toBe("csv");
    expect(params.get("q")).toBe("obras");
    expect(params.has("estado")).toBe(false);
    expect(params.get("scope")).toBe("all");
    expect(fetchMock.mock.calls[0][1]).toEqual({ credentials: "include" });
  });

  it("pide el Excel como `excel`, no como `xlsx`", async () => {
    // `xlsx` es la extensión del fichero, no el literal de la API, que devolvía 422.
    exportar("Excel");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(parametros().get("format")).toBe("excel");
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("avisa al usuario cuando la exportación falla", async () => {
    fetchMock.mockResolvedValue(new Response("", { status: 422 }));
    exportar("Excel");
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
  });

  it("el disparador es un botón de la talla de la consola que nombra su objeto", () => {
    render(<ExportPopover label="Exportar órganos" />);
    expect(screen.getByRole("button", { name: "Exportar órganos" })).toHaveClass("h-8", "md:h-7", "text-tf-meta");
  });
});
