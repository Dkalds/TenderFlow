/**
 * El asistente de punta a punta, con el `useChat` de verdad y el `fetch`
 * doblado: la comparación de varios expedientes (F2.8) y el resumen que la API
 * rechaza.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";

vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
// Sin organización activa: la pregunta va a la personal y la URL no lleva `?organization_id=`.
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => null,
}));
// Los pulgares de cada turno votan con una mutación; su envío lo prueba `chat-thread.test.tsx`.
vi.mock("@/hooks/use-feedback", () => ({ useVotoAsistente: () => ({ mutate: vi.fn() }) }));

import { AsistentePanel } from "@/components/asistente/asistente-panel";
import { useAsistente } from "@/lib/asistente-store";

const fetch = vi.fn();

beforeEach(() => {
  useAsistente.getState().reiniciar();
  vi.stubGlobal("fetch", fetch.mockReset());
});
afterEach(() => vi.unstubAllGlobals());

function abrirCon(expedientes: { id: string; titulo: string }[], origen: "comparacion" | "ficha") {
  render(<AsistentePanel />);
  act(() => useAsistente.getState().abrir({ contexto: { expedientes, origen } }));
}

describe("Asistente — contra la API", { timeout: 30_000 }, () => {
  it("pregunta sobre los tres expedientes y avisa con nombre de lo que no entró", async () => {
    const eventos = [
      {
        ask_meta: {
          contexto: "comparacion",
          id_externo: null,
          ids_externos: ["A", "B", "C"],
          truncado: true,
          expedientes: [
            { id_externo: "A", encontrado: true, has_pliego_text: true, fragmentos: 3, truncado: false },
            { id_externo: "B", encontrado: false },
            { id_externo: "C", encontrado: true, has_pliego_text: true, fragmentos: 3, truncado: true },
          ],
        },
      },
      { text: "[A] pide 3 años [doc:10 p.2]." },
      {
        sources: [{ documento_id: 10, page_number: 2, cita: "tres años", filename: "PCAP.pdf", id_externo: "A" }],
        sin_fuentes: false,
        descartadas: 0,
      },
    ];
    fetch.mockResolvedValue(
      new Response([...eventos.map((e) => JSON.stringify(e)), "[DONE]"].map((dato) => `data: ${dato}\n\n`).join(""), {
        headers: { "content-type": "text/event-stream" },
      }),
    );
    abrirCon(
      ["A", "B", "C"].map((id) => ({ id, titulo: `Expediente ${id}` })),
      "comparacion",
    );
    expect(await screen.findByText(/Pregunta sobre los 3 expedientes a la vez/)).toBeInTheDocument();

    fireEvent.change(screen.getByRole("textbox", { name: "Pregunta al asistente" }), {
      target: { value: "¿Qué solvencia piden?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));

    expect(await screen.findByText("Comparación incompleta", {}, { timeout: 15_000 })).toBeInTheDocument();
    expect(screen.getByText("No se pudo cargar: B.")).toBeInTheDocument();
    expect(screen.getByText(/Pliego recortado para que quepan todos: C\./)).toBeInTheDocument();
    expect(await screen.findByText(/A · PCAP\.pdf, p\. 2/)).toBeInTheDocument();
    // Una comparación no es «respuesta sin el contexto del expediente».
    expect(screen.queryByText("Respuesta sin el contexto de este expediente")).toBeNull();
    expect(JSON.parse(fetch.mock.calls[0][1].body).ids_externos).toEqual(["A", "B", "C"]);
  });

  it("si el resumen falla enseña el mensaje humano y deja plegado el motivo que dio la API", async () => {
    const problema = { title: "Forbidden", status: 403, detail: "CSRF token mismatch" };
    fetch.mockResolvedValue(
      new Response(JSON.stringify(problema), {
        status: 403,
        headers: { "content-type": "application/problem+json" },
      }),
    );
    abrirCon([{ id: "EXP-1", titulo: "Soporte" }], "ficha");
    fireEvent.click(await screen.findByRole("button", { name: "Resumir el expediente" }));

    const aviso = await screen.findByRole("alert", {}, { timeout: 15_000 });
    expect(aviso).toHaveTextContent("No se pudo obtener la respuesta");
    expect(aviso).toHaveTextContent("No tienes permiso para ver esto.");
    expect(fetch.mock.calls[0][0]).toBe("/api/v1/licitaciones/EXP-1/resumen");

    // El motivo crudo solo sale en el plegado.
    const plegado = screen.getByText(/CSRF token mismatch/).closest("details");
    expect(plegado).not.toHaveAttribute("open");
    expect(plegado).toHaveTextContent("Detalle técnico");
    expect(plegado).toHaveTextContent("403 · POST /api/v1/licitaciones/EXP-1/resumen — CSRF token mismatch");
    // Y no queda un turno vacío del asistente: solo lo que se pidió.
    expect(screen.getByText("Resume el expediente «Soporte»")).toBeInTheDocument();
  });
});
