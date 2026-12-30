import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";
import { VotosAsistenteCard } from "../_components/active-learning/votos-asistente-card";

const MODO = { modo: "pregunta", utiles: 3, no_utiles: 1, total: 4 };
const PEOR = { pregunta_hash: "a", modo: "pregunta", negativos: 1, total: 1, ultima_vez: null };

function montar({ modos = [MODO] as unknown[], peores = [] as unknown[], status = 200 } = {}) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (...call: unknown[]) =>
      callUrl(call).includes("/peores") ? jsonResponse(peores, status) : jsonResponse({ dias: 90, modos }),
    ),
  );
  render(<VotosAsistenteCard />, { wrapper: conProveedores() });
}

afterEach(() => vi.unstubAllGlobals());

describe("VotosAsistenteCard", () => {
  it("da el recuento con su población, no un porcentaje", async () => {
    montar();

    expect(await screen.findByText("3 de 4")).toBeInTheDocument();
    expect(screen.queryByText(/%/)).not.toBeInTheDocument();
    // Los otros dos sitios desde los que se vota, sin inventarles un «0 de 0».
    expect(screen.getAllByText("sin votos")).toHaveLength(2);
  });

  it("enseña la pregunta solo si hubo permiso para guardarla", async () => {
    montar({
      peores: [
        { ...PEOR, ejemplo: "¿Qué plazo tiene?" },
        { ...PEOR, pregunta_hash: "b", ejemplo: null },
      ],
    });

    expect(await screen.findByText("¿Qué plazo tiene?")).toBeInTheDocument();
    expect(screen.getByText("Quien votó no dejó guardar el texto")).toBeInTheDocument();
  });

  it("una ficha mal valorada lleva a su expediente y no habla de una pregunta", async () => {
    montar({ peores: [{ ...PEOR, modo: "ficha", ejemplo: null, licitacion_id: "2026/LIC/1" }] });

    expect(await screen.findByRole("link", { name: "2026/LIC/1" })).toHaveAttribute(
      "href",
      "/detalle?lic=2026%2FLIC%2F1",
    );
    expect(screen.queryByText("Quien votó no dejó guardar el texto")).not.toBeInTheDocument();
  });

  it.each([
    ["sin votos lo dice", { modos: [] }, "Nadie ha votado todavía"],
    ["si una de las dos lecturas cae, dice que falló", { status: 500 }, "No se pudieron cargar los votos"],
  ])("%s", async (_caso, respuesta, texto) => {
    montar(respuesta);
    expect(await screen.findByText(texto)).toBeInTheDocument();
  });
});
