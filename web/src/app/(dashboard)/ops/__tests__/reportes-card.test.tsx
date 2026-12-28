import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { ReportesCard } from "../_components/calidad-datos/reportes-card";

/** F6.2 — la vista de Datos enseña cada reporte con su expediente y su comentario. */
function montar(cuerpo: unknown, status = 200) {
  const fetchMock = vi.fn().mockImplementation(() => Promise.resolve(jsonResponse(cuerpo, status)));
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ReportesCard />
    </QueryClientProvider>,
  );
  return fetchMock;
}

const BASE = { creado_en: "2026-12-01T10:00:00+00:00", fuente: "placsp", titulo: "Soporte SAP", comentario: null };

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ReportesCard", () => {
  it("lleva al expediente y dice qué se reportó y con qué comentario", async () => {
    montar({
      total: 3,
      abiertos: 2,
      items: [
        {
          ...BASE,
          id: 1,
          licitacion_id: "2026/LIC/1",
          tipo: "importe",
          titulo: "Soporte SAP",
          comentario: "Lleva IVA",
        },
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
    expect(screen.getByText("2 por contrastar")).toBeInTheDocument();
  });

  it("dice en qué acabó cada uno y no reabre lo que cerró una persona", async () => {
    const cerrado = { ...BASE, tipo: "importe", resuelto_en: "2026-12-02T10:00:00+00:00" };
    const fetchMock = montar({
      total: 3,
      abiertos: 0,
      items: [
        { ...cerrado, id: 1, licitacion_id: "A", estado: "corregido", regla: "la_fuente_dice_otra_cosa" },
        { ...cerrado, id: 2, licitacion_id: "B", estado: "no_contrastable", regla: "la_fuente_no_lo_publica" },
        { ...cerrado, id: 3, licitacion_id: "C", estado: "coincide_con_la_fuente", regla: null },
      ],
    });

    expect(await screen.findByText(/la fuente publica otro dato y ya se ha guardado/)).toBeInTheDocument();
    expect(screen.getByText(/la fuente no publica este dato/)).toBeInTheDocument();
    expect(screen.getByText("3 recibidos")).toBeInTheDocument();
    expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "El dato es correcto: Importe erróneo, A",
      "Ya está corregido: Importe erróneo, B",
      "El dato es correcto: Importe erróneo, B",
    ]);

    fireEvent.click(screen.getByRole("button", { name: "Ya está corregido: Importe erróneo, B" }));
    expect(fetchMock.mock.calls.some((c) => callMethod(c) === "POST")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: /^Confirmar: ya está corregido/ }));
    await waitFor(() => {
      const post = fetchMock.mock.calls.find((c) => callMethod(c) === "POST");
      expect(post && callUrl(post)).toBe("/api/v1/admin/revision/reportes/2/resolver");
      expect(JSON.parse(String((post?.[1] as RequestInit).body))).toEqual({ aceptar: true });
    });
  });

  it("sin reportes lo dice", async () => {
    montar({ total: 0, abiertos: 0, items: [] });
    expect(await screen.findByText("Nadie ha reportado nada")).toBeInTheDocument();
  });

  it("con la consulta caída no afirma que no hay reportes", async () => {
    montar({ detail: "boom" }, 500);
    expect(await screen.findByText("No se pudieron cargar los reportes")).toBeInTheDocument();
    expect(screen.queryByText("Nadie ha reportado nada")).not.toBeInTheDocument();
  });
});
