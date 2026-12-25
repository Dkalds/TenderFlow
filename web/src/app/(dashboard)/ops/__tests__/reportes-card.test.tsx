import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { jsonResponse } from "@/hooks/__tests__/fetch-call";
import { ReportesCard } from "../_components/calidad-datos/reportes-card";

/** F6.2 — la vista de Datos enseña cada reporte con su expediente y su comentario. */
function montar(cuerpo: unknown, status = 200) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(cuerpo, status)));
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ReportesCard />
    </QueryClientProvider>,
  );
}

const BASE = { creado_en: "2026-12-01T10:00:00+00:00", fuente: "placsp" };

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ReportesCard", () => {
  it("lleva al expediente y dice qué se reportó y con qué comentario", async () => {
    montar({
      total: 3,
      items: [
        { ...BASE, id: 1, licitacion_id: "2026/LIC/1", tipo: "importe", titulo: "Soporte SAP", comentario: "Lleva IVA" },
        { ...BASE, id: 2, licitacion_id: "X-2", tipo: "ccaa", titulo: null, comentario: null },
      ],
    });

    expect(await screen.findByRole("link", { name: "Soporte SAP" })).toHaveAttribute(
      "href",
      "/detalle?lic=2026%2FLIC%2F1",
    );
    expect(screen.getByText("Importe erróneo")).toBeInTheDocument();
    expect(screen.getByText("Lleva IVA")).toBeInTheDocument();
    // Sin expediente no hay enlace a una ficha que daría 404.
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByText("Sin comentario")).toBeInTheDocument();
    // La lista está recortada y lo dice.
    expect(screen.getByText(/Se enseñan 2 de 3/)).toBeInTheDocument();
  });

  it("sin reportes lo dice", async () => {
    montar({ total: 0, items: [] });
    expect(await screen.findByText("Nadie ha reportado nada")).toBeInTheDocument();
  });

  it("con la consulta caída no afirma que no hay reportes", async () => {
    montar({ detail: "boom" }, 500);
    expect(await screen.findByText("No se pudieron cargar los reportes")).toBeInTheDocument();
    expect(screen.queryByText("Nadie ha reportado nada")).not.toBeInTheDocument();
  });
});
