import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { ResolucionesBlock, RecurridoBadge } from "@/components/resoluciones-block";
import { apiGet } from "@/lib/api-client";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiGet: vi.fn(() => new Promise(() => {})),
}));

/** Sin `items`, la consulta se queda cargando (o falla, si el doble lo dice). */
function pintar(Bloque: typeof ResolucionesBlock | typeof RecurridoBadge, items?: unknown[]) {
  const client = crearQueryClientDePrueba();
  if (items) client.setQueryData(["resoluciones", "L1"], { items });
  return render(<Bloque licitacionId="L1" />, { wrapper: conProveedores(client) });
}

const SIN_RECURSOS = "No consta ninguna resolución del TACRC para este expediente.";

const RESUELTA = {
  id: 1,
  tribunal: "tacrc",
  numero_resolucion: "123/2024",
  numero_recurso: "R-9",
  fecha: "2024-06-01",
  sentido: "estimado",
  url_pdf: "https://example.org/res.pdf",
  resumen: "Estimado parcialmente",
};
const SIN_SENTIDO = {
  id: 2,
  tribunal: "oarc",
  numero_resolucion: "9/2024",
  numero_recurso: null,
  fecha: null,
  sentido: null,
  url_pdf: null,
  resumen: null,
};

describe("ResolucionesBlock", () => {
  it("sin resoluciones dice que no consta ninguna", () => {
    pintar(ResolucionesBlock, []);
    expect(screen.getByText(SIN_RECURSOS)).toBeInTheDocument();
  });

  it("mientras carga pinta el esqueleto, no el vacío", () => {
    const { container } = pintar(ResolucionesBlock);
    expect(container.querySelector('[data-slot="skeleton"]')).not.toBeNull();
    expect(screen.queryByText(SIN_RECURSOS)).not.toBeInTheDocument();
  });

  it("si /resoluciones falla lo dice en línea: no puede parecer «sin recursos»", async () => {
    vi.mocked(apiGet).mockRejectedValueOnce(new Error("Error del servidor"));
    pintar(ResolucionesBlock);
    expect(await screen.findByText("No se pudo comprobar si hay recursos")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reintentar/i })).toBeInTheDocument();
    expect(screen.queryByText(SIN_RECURSOS)).not.toBeInTheDocument();
  });

  it("un url_pdf que no es http(s) no llega a ser un enlace", () => {
    pintar(ResolucionesBlock, [{ ...RESUELTA, url_pdf: "javascript:alert(1)" }]);
    expect(screen.getByText("Estimado")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Ver resolución/ })).not.toBeInTheDocument();
  });

  it("un tribunal o número que falta no rompe la fila", () => {
    pintar(ResolucionesBlock, [{ ...SIN_SENTIDO, tribunal: null, numero_resolucion: null }]);
    expect(screen.getAllByText("Resolución").length).toBeGreaterThan(0);
  });

  it("renders resolutions with sentido labels and a PDF link", () => {
    pintar(ResolucionesBlock, [RESUELTA, SIN_SENTIDO]);
    // «Resolución» es el rótulo de la que no trae sentido.
    for (const texto of ["Recursos", "Estimado", /TACRC 123\/2024/, "Recurso nº R-9", "Resolución"]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: /Ver resolución/ })).toHaveAttribute("href", RESUELTA.url_pdf);
  });
});

describe("RecurridoBadge", () => {
  it.each([
    ["sin resoluciones", []],
    ["mientras carga", undefined],
  ])("%s no reserva sitio en la cabecera", (_caso, items) => {
    expect(pintar(RecurridoBadge, items).container.firstChild).toBeNull();
  });

  it("renders a badge when resolutions exist", () => {
    pintar(RecurridoBadge, [RESUELTA]);
    expect(screen.getByText("Recurrido")).toBeInTheDocument();
  });

  it("si la consulta falla no calla: dice que los recursos están sin comprobar", async () => {
    vi.mocked(apiGet).mockRejectedValueOnce(new Error("Error del servidor"));
    pintar(RecurridoBadge);
    expect(await screen.findByText("Recursos sin comprobar")).toBeInTheDocument();
  });
});
