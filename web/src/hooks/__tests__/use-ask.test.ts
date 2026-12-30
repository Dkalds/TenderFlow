/**
 * Tests for src/hooks/use-ask.ts (useChat + useAskModels).
 *
 * Strategy:
 *  - Mock `@/lib/ask-stream` so streamAsk is a vi.fn() we fully control.
 *  - useAskModels va por el cliente tipado (`apiGet`); se sustituye el fetch
 *    global y se leen las llamadas con los helpers de `./fetch-call`.
 *  - Each renderHook gets a fresh QueryClient (retry: false) to avoid state bleed.
 */

import { renderHook, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { ApiError } from "@/lib/api-client";
import type { AskParams, AskStreamResult, ResumenParams } from "@/lib/ask-stream";
import { callUrl, jsonResponse } from "./fetch-call";

// ── Mock ask-stream before importing the hook ──────────────────────────────────
const mockStreamAsk = vi.fn<(params: AskParams) => Promise<AskStreamResult>>();
const mockStreamResumen = vi.fn<(params: ResumenParams) => Promise<AskStreamResult>>();

vi.mock("@/lib/ask-stream", () => ({
  streamAsk: (...args: Parameters<typeof mockStreamAsk>) => mockStreamAsk(...args),
  streamResumen: (...args: Parameters<typeof mockStreamResumen>) => mockStreamResumen(...args),
}));

// Sin esto el hook pide `/organizations` de verdad, y la respuesta (organización
// resuelta) cambia a mitad de test la identidad de sus callbacks.
vi.mock("@/hooks/use-organization", () => ({ useActiveOrganizationId: () => undefined }));

// ── Subject under test ─────────────────────────────────────────────────────────
import { useChat, useAskModels } from "@/hooks/use-ask";

// ── Helpers ────────────────────────────────────────────────────────────────────

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return React.createElement(QueryClientProvider, { client: queryClient }, children);
  };
}

function makeResult(overrides: Partial<AskStreamResult> = {}): AskStreamResult {
  return {
    answer: "",
    fuentes: [],
    degraded: null,
    resumenMeta: null,
    askMeta: null,
    sources: null,
    fuentesOrganizacion: [],
    ...overrides,
  };
}

// ── Setup / teardown ───────────────────────────────────────────────────────────

beforeEach(() => {
  mockStreamAsk.mockReset();
  mockStreamResumen.mockReset();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// ── useChat tests ──────────────────────────────────────────────────────────────

describe("useChat", () => {
  it("returns the initial idle state", () => {
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    expect(result.current.messages).toEqual([]);
    expect(result.current.streaming).toBe(false);
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
    expect(typeof result.current.send).toBe("function");
    expect(typeof result.current.stop).toBe("function");
    expect(typeof result.current.reset).toBe("function");
  });

  it("ignores empty / whitespace-only questions", async () => {
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("   ");
    });

    expect(mockStreamAsk).not.toHaveBeenCalled();
    expect(result.current.messages).toEqual([]);
  });

  it("appends user + assistant turns and streams tokens into the last turn", async () => {
    let resolveStream!: (v: AskStreamResult) => void;
    mockStreamAsk.mockImplementation(({ onToken }) => {
      return new Promise<AskStreamResult>((resolve) => {
        onToken("Hola ");
        resolveStream = (r) => {
          onToken(r.answer);
          resolve(r);
        };
      });
    });

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    act(() => {
      void result.current.send("Saluda");
    });

    await waitFor(() => expect(result.current.loading).toBe(true));
    expect(result.current.streaming).toBe(true);
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[0]).toEqual({ role: "user", content: "Saluda" });
    expect(result.current.messages[1].role).toBe("assistant");
    expect(result.current.messages[1].content).toBe("Hola ");

    await act(async () => {
      resolveStream(makeResult({ answer: "Hola mundo" }));
    });

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.messages[1].content).toBe("Hola mundo");
    expect(result.current.streaming).toBe(false);
  });

  it("sends the previous turns as messages history on the next send", async () => {
    mockStreamAsk.mockImplementation(async ({ onToken }) => {
      onToken("Respuesta 1");
      return makeResult({ answer: "Respuesta 1" });
    });

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("Primera pregunta");
    });
    await act(async () => {
      await result.current.send("¿Y el plazo?");
    });

    expect(mockStreamAsk).toHaveBeenCalledTimes(2);
    const secondCall = mockStreamAsk.mock.calls[1][0];
    expect(secondCall.question).toBe("¿Y el plazo?");
    expect(secondCall.messages).toEqual([
      { role: "user", content: "Primera pregunta" },
      { role: "assistant", content: "Respuesta 1" },
    ]);
  });

  it("passes model and topK to streamAsk", async () => {
    mockStreamAsk.mockResolvedValue(makeResult({ answer: "ok" }));

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("pregunta", { model: "gpt-4o", topK: 5 });
    });

    expect(mockStreamAsk).toHaveBeenCalledWith(
      expect.objectContaining({
        question: "pregunta",
        model: "gpt-4o",
        topK: 5,
      }),
    );
  });

  it("los expedientes de una pregunta viajan con ella y quedan en el turno", async () => {
    // El Investigador elige el alcance en cada pregunta: lo marcado en la
    // lista, o nada. El turno recuerda lo que se pidió para que el hilo pueda
    // avisar si la respuesta salió de otro sitio.
    mockStreamAsk.mockResolvedValue(makeResult({ answer: "ok" }));
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("compara", { idsExternos: ["A", "B"] });
    });

    expect(mockStreamAsk).toHaveBeenLastCalledWith(expect.objectContaining({ idsExternos: ["A", "B"] }));
    expect(result.current.messages[1].expedientesPedidos).toEqual(["A", "B"]);
  });

  it("una lista vacía es «sobre todo», y el turno no espera ningún expediente", async () => {
    mockStreamAsk.mockResolvedValue(makeResult({ answer: "ok" }));
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("¿qué hay?", { idsExternos: [] });
    });

    expect(mockStreamAsk).toHaveBeenLastCalledWith(expect.objectContaining({ idsExternos: [] }));
    expect(result.current.messages[1].expedientesPedidos).toBeUndefined();
  });

  it("reset() y send() en el mismo gesto no arrastran el historial anterior", async () => {
    // «Conversación nueva y preguntar» de la caja del Investigador: `send` lee
    // el historial de una referencia que el efecto sincroniza tras el render.
    mockStreamAsk.mockResolvedValue(makeResult({ answer: "Respuesta" }));
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });
    await act(async () => {
      await result.current.send("Primera pregunta");
    });

    await act(async () => {
      result.current.reset();
      await result.current.send("Otra conversación");
    });

    expect(mockStreamAsk.mock.calls.at(-1)?.[0].messages).toEqual([]);
    expect(result.current.messages.map((m) => m.content)).toEqual(["Otra conversación", "Respuesta"]);
  });

  it("attaches fuentes and degraded metadata to the assistant turn", async () => {
    const fuentes = [{ id_externo: "EXP-1", titulo: "T", chunks: [{ chunk_index: 0, texto: "frag" }] }];
    // `degraded` es lo que avisa de que la respuesta es parcial.
    const degraded = { reason: "sin_proveedor", docs: [] };
    mockStreamAsk.mockResolvedValue(makeResult({ answer: "respuesta", fuentes, degraded }));

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("pregunta");
    });

    const last = result.current.messages[1];
    expect(last.content).toBe("respuesta");
    expect(last.fuentes).toEqual(fuentes);
    expect(last.degraded).toEqual(degraded);
  });

  it("sets error and drops the empty assistant placeholder on failure", async () => {
    // El error se guarda entero, no su mensaje: el hilo saca de él el estado
    // (mensaje humano) y el `detail` de la API (detalle técnico plegado).
    const rechazo = new ApiError(503, "Servicio temporalmente no disponible.", undefined, "POST /api/v1/ask");
    mockStreamAsk.mockRejectedValue(rechazo);

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("¿Falla el servidor?");
    });

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe(rechazo);
    // El turno user queda; el placeholder assistant vacío se elimina.
    expect(result.current.messages).toHaveLength(1);
    expect(result.current.messages[0].role).toBe("user");
  });

  it("uses 'Error desconocido' for non-Error throws", async () => {
    mockStreamAsk.mockRejectedValue("string error");

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("¿Algo raro?");
    });

    await waitFor(() => expect(result.current.error?.message).toBe("Error desconocido"));
    expect(result.current.error).toBeInstanceOf(Error);
  });

  it("silently swallows AbortError (request cancelled)", async () => {
    const abortError = new DOMException("The user aborted a request.", "AbortError");
    mockStreamAsk.mockRejectedValue(abortError);

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("Pregunta cancelada");
    });

    expect(result.current.error).toBeNull();
  });

  it("reset() clears the conversation and error state", async () => {
    mockStreamAsk.mockRejectedValue(new Error("fallo"));

    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.send("pregunta");
    });
    await waitFor(() => expect(result.current.error?.message).toBe("fallo"));

    act(() => {
      result.current.reset();
    });

    expect(result.current.messages).toEqual([]);
    expect(result.current.error).toBeNull();
    expect(result.current.streaming).toBe(false);
    expect(result.current.loading).toBe(false);
  });
});

// ── useAskModels tests ─────────────────────────────────────────────────────────

// El resumen del expediente era una pestaña aparte de la ficha, con su propio
// estado. Desde 2026-10 es un turno más de la única conversación del
// asistente: se lee en el mismo hilo y las preguntas de después lo tienen en
// el historial.
describe("useChat — resumen del expediente", () => {
  const META = {
    has_pliego_text: false,
    truncated: false,
    cached: true,
    documentos: [{ tipo: "PCAP", filename: "pcap.pdf", status: "pending" }],
  };

  it("resumir() añade el turno y emite en él el resumen con sus metadatos", async () => {
    mockStreamResumen.mockImplementation(async ({ onToken, onResumenMeta }) => {
      onResumenMeta?.(META);
      onToken("Resumen parcial");
      return makeResult({ answer: "Resumen completo", resumenMeta: META });
    });
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-1", titulo: "Mantenimiento SAP" });
    });

    expect(mockStreamResumen.mock.calls[0][0]).toMatchObject({ idExterno: "EXP-1", force: false });
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[0]).toMatchObject({
      role: "user",
      content: "Resume el expediente «Mantenimiento SAP»",
    });
    expect(result.current.messages[1]).toMatchObject({
      role: "assistant",
      modo: "resumen",
      content: "Resumen completo",
      resumenMeta: META,
      expedientesPedidos: ["EXP-1"],
    });
    expect(result.current.loading).toBe(false);
  });

  it("«Regenerar» reescribe ese resumen en su sitio, forzando al proveedor", async () => {
    mockStreamResumen.mockResolvedValueOnce(makeResult({ answer: "Primero" }));
    mockStreamResumen.mockResolvedValueOnce(makeResult({ answer: "Segundo" }));
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-1", titulo: "T" });
    });
    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-1", titulo: "T", force: true, indice: 1 });
    });

    expect(mockStreamResumen.mock.calls[1][0]).toMatchObject({ force: true });
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[1].content).toBe("Segundo");
  });

  it("regenerarResumen(i) rehace el turno i con su expediente, sin que el llamante lo repita", async () => {
    mockStreamResumen.mockResolvedValueOnce(makeResult({ answer: "Primero" }));
    mockStreamResumen.mockResolvedValueOnce(makeResult({ answer: "Segundo" }));
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-9", titulo: "T" });
    });
    const regenerar = result.current.regenerarResumen;
    await act(async () => {
      await result.current.regenerarResumen(1);
    });

    expect(mockStreamResumen.mock.calls[1][0]).toMatchObject({ idExterno: "EXP-9", force: true });
    expect(result.current.messages[1].content).toBe("Segundo");
    // Estable entre renders: los turnos del hilo van memorizados.
    expect(result.current.regenerarResumen).toBe(regenerar);
  });

  it("la pregunta de después lleva el resumen en el historial", async () => {
    mockStreamResumen.mockResolvedValue(makeResult({ answer: "El objeto es soporte SAP." }));
    mockStreamAsk.mockResolvedValue(makeResult({ answer: "Tres años." }));
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-1", titulo: "T" });
    });
    await act(async () => {
      await result.current.send("¿Y el plazo?", { idsExternos: ["EXP-1"] });
    });

    expect(mockStreamAsk.mock.calls[0][0].messages).toEqual([
      { role: "user", content: "Resume el expediente «T»" },
      { role: "assistant", content: "El objeto es soporte SAP." },
    ]);
  });

  it("si el resumen falla, queda el error y no un turno vacío", async () => {
    const rechazo = new ApiError(403, "Forbidden", undefined, "POST /api/v1/licitaciones/EXP-1/resumen");
    mockStreamResumen.mockRejectedValue(rechazo);
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-1", titulo: "T" });
    });

    expect(result.current.error).toBe(rechazo);
    expect(result.current.messages).toHaveLength(1);
    expect(result.current.messages[0].role).toBe("user");
  });

  it("si «Regenerar» falla a medias, vuelve el resumen que había", async () => {
    mockStreamResumen.mockResolvedValueOnce(makeResult({ answer: "Primero" }));
    mockStreamResumen.mockImplementationOnce(async ({ onToken }) => {
      onToken("Segundo a med");
      throw new Error("se cortó");
    });
    const { result } = renderHook(() => useChat(), { wrapper: createWrapper() });

    await act(async () => {
      await result.current.resumir({ idExterno: "EXP-1", titulo: "T" });
    });
    await act(async () => {
      await result.current.regenerarResumen(1);
    });

    expect(result.current.error?.message).toBe("se cortó");
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[1].content).toBe("Primero");
  });
});

describe("useAskModels", () => {
  it("reads the models list off the API contract", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementation(() => Promise.resolve(jsonResponse({ default: "gpt-4", models: ["gpt-4", "gpt-3.5"] })));
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useAskModels(), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(["gpt-4", "gpt-3.5"]);
    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/ask/models");
  });

  it("no guarda un 5xx como lista vacía: queda en error y se vuelve a pedir", async () => {
    // Con `staleTime: Infinity`, convertir el fallo en `[]` lo dejaba en caché
    // como éxito toda la sesión: un 500 pasajero vaciaba el selector de modelo
    // hasta recargar. El selector se queda igual con `undefined` (valor por
    // defecto) y una consulta en error sí se reintenta al volver a montarse.
    const fetchMock = vi
      .fn()
      .mockImplementationOnce(() => Promise.resolve(jsonResponse({ detail: "boom" }, 500)))
      .mockImplementation(() => Promise.resolve(jsonResponse({ default: "gpt-4", models: ["gpt-4"] })));
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useAskModels(), {
      wrapper: createWrapper(),
    });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.data).toBeUndefined();

    await act(async () => {
      await result.current.refetch();
    });
    await waitFor(() => expect(result.current.data).toEqual(["gpt-4"]));
  });
});
