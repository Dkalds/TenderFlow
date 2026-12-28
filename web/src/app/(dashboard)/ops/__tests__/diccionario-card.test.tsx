import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";

/**
 * Diccionario de tecnologías: una palabra demasiado común mete miles de
 * expedientes ajenos en el radar de todos, así que nada se guarda sin haber
 * enseñado antes cuántos traería.
 */

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() } }));

import { DiccionarioCard } from "../_components/active-learning/diccionario-card";

const termino = (keyword: string, tecnologia = "SAP") => ({
  tecnologia,
  keyword,
  activa: true,
  origen: "semilla",
  updated_at: null,
});

const TABLA = {
  version: "v1",
  fuente: "tabla",
  tecnologias: 2,
  keywords: 3,
  items: [termino("s/4hana"), termino("abap"), termino("dynamics", "Microsoft")],
};
const SERIE = { ...TABLA, fuente: "semilla", items: [] };

function montar(diccionario: unknown = TABLA) {
  const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const url = callUrl(call);
    if (url.includes("/feedback/taxonomia")) {
      return Promise.resolve(
        jsonResponse({
          etiquetas: [
            { codigo: "SAP", etiqueta: "SAP", tipo: "fabricante" },
            { codigo: "Microsoft", etiqueta: "Microsoft", tipo: "fabricante" },
          ],
        }),
      );
    }
    if (url.includes("/impacto")) {
      return Promise.resolve(jsonResponse({ keyword: "fiori", dias: 90, expedientes_nuevos: 42000 }));
    }
    if (url.includes("/sembrar")) return Promise.resolve(jsonResponse({ status: "ok" }));
    if (callMethod(call) === "PUT") {
      return Promise.resolve(jsonResponse({ ...TABLA, items: [...TABLA.items, termino("fiori")] }));
    }
    return Promise.resolve(jsonResponse(diccionario));
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DiccionarioCard />
    </QueryClientProvider>,
  );
  return fetchMock;
}

const escrituras = (fetchMock: ReturnType<typeof vi.fn>) => fetchMock.mock.calls.filter((c) => callMethod(c) !== "GET");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("DiccionarioCard", () => {
  it("enseña las palabras de la tecnología elegida, y solo esas", async () => {
    montar();

    expect(await screen.findByRole("button", { name: "Retirar abap" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retirar dynamics" })).not.toBeInTheDocument();
  });

  it("no guarda una palabra sin enseñar antes su impacto", async () => {
    const fetchMock = montar();

    fireEvent.change(await screen.findByLabelText("Palabra nueva"), { target: { value: " fiori " } });
    fireEvent.click(screen.getByRole("button", { name: "Ver impacto" }));

    expect(
      await screen.findByText(
        /«fiori» aparece en 42\.000 expedientes guardados sin tecnología, de los últimos 90 días/,
      ),
    ).toBeInTheDocument();
    // La cifra no es el total de lo que entraría, y el aviso no lo calla.
    expect(screen.getByText(/Faltan los que hoy se descartan al entrar/)).toBeInTheDocument();
    expect(escrituras(fetchMock)).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: "Añadir a SAP" }));
    expect(await screen.findByRole("button", { name: "Retirar fiori" })).toBeInTheDocument();
    const [put] = escrituras(fetchMock);
    expect(JSON.parse(String((put[1] as RequestInit).body))).toEqual({ tecnologia: "SAP", keyword: "fiori" });
  });

  it("cambiar la palabra tira el impacto medido, que era de otra", async () => {
    montar();
    const campo = await screen.findByLabelText("Palabra nueva");

    fireEvent.change(campo, { target: { value: "fiori" } });
    fireEvent.click(screen.getByRole("button", { name: "Ver impacto" }));
    await screen.findByRole("button", { name: "Añadir a SAP" });
    fireEvent.change(campo, { target: { value: "gestión" } });

    await waitFor(() => expect(screen.queryByRole("button", { name: "Añadir a SAP" })).not.toBeInTheDocument());
  });

  it("una palabra repetida se dice en el campo y no se mide", async () => {
    const fetchMock = montar();

    fireEvent.change(await screen.findByLabelText("Palabra nueva"), { target: { value: "ABAP" } });
    fireEvent.click(screen.getByRole("button", { name: "Ver impacto" }));

    expect(await screen.findByText("Ya está en SAP.")).toBeInTheDocument();
    expect(fetchMock.mock.calls.some((c) => callUrl(c).includes("/impacto"))).toBe(false);
  });

  it("retirar pide confirmación y manda la palabra codificada", async () => {
    const fetchMock = montar();

    fireEvent.click(await screen.findByRole("button", { name: "Retirar s/4hana" }));
    expect(escrituras(fetchMock)).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Sí, retirar" }));

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(callMethod(escrituras(fetchMock)[0])).toBe("DELETE");
    expect(callUrl(escrituras(fetchMock)[0])).toContain("tecnologia=SAP&keyword=s%2F4hana");
  });

  it("con la lista de serie no deja editar: ofrece la copia", async () => {
    const fetchMock = montar(SERIE);

    const copiar = await screen.findByRole("button", { name: "Crear copia editable" });
    expect(screen.queryByLabelText("Palabra nueva")).not.toBeInTheDocument();
    fireEvent.click(copiar);

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(callUrl(escrituras(fetchMock)[0])).toBe("/api/v1/tecnologias/keywords/sembrar");
  });

  it("con la lista de serie deja retirar lo que se añadió solo", async () => {
    const fetchMock = montar({ ...SERIE, items: [{ ...termino("zetadesk", "Microsoft"), origen: "auto" }] });

    fireEvent.click(await screen.findByRole("button", { name: "Retirar zetadesk (Microsoft)" }));
    fireEvent.click(screen.getByRole("button", { name: "Sí, retirar" }));

    await waitFor(() => expect(escrituras(fetchMock)).toHaveLength(1));
    expect(callMethod(escrituras(fetchMock)[0])).toBe("DELETE");
    expect(callUrl(escrituras(fetchMock)[0])).toContain("tecnologia=Microsoft&keyword=zetadesk");
  });
});
