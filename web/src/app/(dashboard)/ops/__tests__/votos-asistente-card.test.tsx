import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { VotosAsistenteCard } from "../_components/active-learning/votos-asistente-card";

/** Los pulgares del chat se guardaban y ninguna pantalla los enseñaba. */
function montar(modos: unknown[], peores: unknown[], status = 200) {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockImplementation((...call: unknown[]) =>
        Promise.resolve(
          callUrl(call).includes("/peores") ? jsonResponse(peores, status) : jsonResponse({ dias: 90, modos }),
        ),
      ),
  );
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <VotosAsistenteCard />
    </QueryClientProvider>,
  );
}

const MODO = { modo: "pregunta", utiles: 3, no_utiles: 1, total: 4 };
const PEOR = { pregunta_hash: "a", modo: "pregunta", negativos: 1, total: 1, ultima_vez: null };

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("VotosAsistenteCard", () => {
  it("da el recuento con su población, no un porcentaje", async () => {
    montar([MODO], []);

    expect(await screen.findByText("3 de 4")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
    // Los otros dos sitios desde los que se vota, sin inventarles un «0 de 0».
    expect(screen.getAllByText("sin votos")).toHaveLength(2);
  });

  it("enseña la pregunta solo si hubo permiso para guardarla", async () => {
    montar(
      [MODO],
      [
        { ...PEOR, ejemplo: "¿Qué plazo tiene?" },
        { ...PEOR, pregunta_hash: "b", ejemplo: null },
      ],
    );

    expect(await screen.findByText("¿Qué plazo tiene?")).toBeInTheDocument();
    expect(screen.getByText("Quien votó no dejó guardar el texto")).toBeInTheDocument();
  });

  it("una ficha mal valorada lleva a su expediente y no habla de una pregunta", async () => {
    montar([MODO], [{ ...PEOR, modo: "ficha", ejemplo: null, licitacion_id: "2026/LIC/1" }]);

    expect(await screen.findByRole("link", { name: "2026/LIC/1" })).toHaveAttribute(
      "href",
      "/detalle?lic=2026%2FLIC%2F1",
    );
    expect(screen.queryByText("Quien votó no dejó guardar el texto")).not.toBeInTheDocument();
  });

  it("sin votos lo dice", async () => {
    montar([], []);
    expect(await screen.findByText("Nadie ha votado todavía")).toBeInTheDocument();
  });

  it("si una de las dos lecturas cae, dice que falló", async () => {
    montar([MODO], [], 500);
    expect(await screen.findByText("No se pudieron cargar los votos")).toBeInTheDocument();
  });
});
