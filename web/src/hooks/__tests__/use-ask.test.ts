import { act, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useAskModels, useChat } from "@/hooks/use-ask";
import { ApiError } from "@/lib/api-client";
import { type AskStreamResult, streamAsk, streamResumen } from "@/lib/ask-stream";
import { montar, pedidas, respuesta as respuestaApi, servir } from "./entorno";

vi.mock("@/lib/ask-stream", () => ({ streamAsk: vi.fn(), streamResumen: vi.fn() }));
// La organización resuelta a mitad de test cambiaría la identidad de los callbacks.
vi.mock("@/hooks/use-organization", () => ({ useActiveOrganizationId: () => undefined }));

const preguntar = vi.mocked(streamAsk);
const resumirApi = vi.mocked(streamResumen);

const respuesta = (answer: string, extra: Partial<AskStreamResult> = {}): AskStreamResult => ({
  answer,
  fuentes: [],
  degraded: null,
  resumenMeta: null,
  askMeta: null,
  sources: null,
  fuentesOrganizacion: [],
  ...extra,
});

type Chat = ReturnType<typeof useChat>;

function montarChat() {
  const { result } = montar(() => useChat());
  return {
    result,
    send: (...args: Parameters<Chat["send"]>) => act(() => result.current.send(...args)),
    resumir: (...args: Parameters<Chat["resumir"]>) => act(() => result.current.resumir(...args)),
  };
}

afterEach(() => void vi.resetAllMocks());

describe("useChat", () => {
  it("empieza vacío, y una pregunta en blanco no cambia nada", async () => {
    const { result, send } = montarChat();
    const vacio = { messages: [], streaming: false, loading: false, error: null };
    expect(result.current).toMatchObject(vacio);

    await send("   ");

    expect(preguntar).not.toHaveBeenCalled();
    expect(result.current).toMatchObject(vacio);
  });

  it("añade los turnos de usuario y asistente y va escribiendo la respuesta en el último", async () => {
    let terminar!: () => void;
    preguntar.mockImplementation(({ onToken }) => {
      onToken("Hola ");
      return new Promise((resolve) => (terminar = () => resolve(respuesta("Hola mundo"))));
    });
    const { result } = montarChat();

    act(() => void result.current.send("Saluda"));

    await waitFor(() => expect(result.current).toMatchObject({ loading: true, streaming: true }));
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[0]).toEqual({ role: "user", content: "Saluda" });
    expect(result.current.messages[1]).toMatchObject({ role: "assistant", content: "Hola " });

    await act(async () => terminar());

    await waitFor(() => expect(result.current).toMatchObject({ loading: false, streaming: false }));
    expect(result.current.messages[1].content).toBe("Hola mundo");
  });

  it("manda los turnos anteriores como historial de la siguiente pregunta", async () => {
    preguntar.mockResolvedValue(respuesta("Respuesta 1"));
    const { send } = montarChat();

    await send("Primera pregunta");
    await send("¿Y el plazo?");

    expect(preguntar).toHaveBeenCalledTimes(2);
    expect(preguntar.mock.calls[1][0]).toMatchObject({
      question: "¿Y el plazo?",
      messages: [
        { role: "user", content: "Primera pregunta" },
        { role: "assistant", content: "Respuesta 1" },
      ],
    });
  });

  it("modelo, topK y expedientes viajan con la pregunta, y el turno recuerda los expedientes", async () => {
    // El hilo avisa si la respuesta salió de otro sitio que lo pedido.
    preguntar.mockResolvedValue(respuesta("ok"));
    const { result, send } = montarChat();

    await send("compara", { model: "gpt-4o", topK: 5, idsExternos: ["A", "B"] });

    expect(preguntar).toHaveBeenLastCalledWith(
      expect.objectContaining({ question: "compara", model: "gpt-4o", topK: 5, idsExternos: ["A", "B"] }),
    );
    expect(result.current.messages[1].expedientesPedidos).toEqual(["A", "B"]);
  });

  it("una lista vacía es «sobre todo», y el turno no espera ningún expediente", async () => {
    preguntar.mockResolvedValue(respuesta("ok"));
    const { result, send } = montarChat();

    await send("¿qué hay?", { idsExternos: [] });

    expect(preguntar).toHaveBeenLastCalledWith(expect.objectContaining({ idsExternos: [] }));
    expect(result.current.messages[1].expedientesPedidos).toBeUndefined();
  });

  it("reset() y send() en el mismo gesto no arrastran el historial anterior", async () => {
    preguntar.mockResolvedValue(respuesta("Respuesta"));
    const { result, send } = montarChat();
    await send("Primera pregunta");

    await act(async () => {
      result.current.reset();
      await result.current.send("Otra conversación");
    });

    expect(preguntar.mock.lastCall?.[0].messages).toEqual([]);
    expect(result.current.messages.map((m) => m.content)).toEqual(["Otra conversación", "Respuesta"]);
  });

  it("guarda las fuentes en el turno de la respuesta, y si es parcial", async () => {
    const fuentes = [{ id_externo: "EXP-1", titulo: "T", chunks: [{ chunk_index: 0, texto: "frag" }] }];
    const degraded = { reason: "sin_proveedor", docs: [] };
    preguntar.mockResolvedValue(respuesta("respuesta", { fuentes, degraded }));
    const { result, send } = montarChat();

    await send("pregunta");

    expect(result.current.messages[1]).toMatchObject({ content: "respuesta", fuentes, degraded });
  });

  it.each([
    [
      "salió sin respuesta",
      () => preguntar.mockResolvedValueOnce(respuesta("", { degraded: { reason: "x", docs: [] } })),
    ],
    ["falló", () => preguntar.mockRejectedValueOnce(new ApiError(503, "caída"))],
  ])("reintentar lo que %s repite la misma pregunta en su sitio, con su alcance", async (_caso, falla) => {
    preguntar.mockResolvedValue(respuesta("Tres meses."));
    const { result, send } = montarChat();
    await send("La primera");
    falla();
    await send("¿Qué plazo tiene?", { idsExternos: ["EXP-1"], model: "m" });

    await act(() => result.current.reintentar());

    const [segunda, repetida] = preguntar.mock.calls.slice(1).map(([pedido]) => pedido);
    expect(repetida).toMatchObject({ question: "¿Qué plazo tiene?", idsExternos: ["EXP-1"], model: "m" });
    expect(repetida.messages).toEqual(segunda.messages);
    expect(result.current.error).toBeNull();
    expect(result.current.messages.map((m) => m.content)).toEqual([
      "La primera",
      "Tres meses.",
      "¿Qué plazo tiene?",
      "Tres meses.",
    ]);
  });

  it("con un resumen regenerado después, reintentar repite la pregunta sin respuesta y no el resumen", async () => {
    resumirApi.mockResolvedValue(respuesta("Objeto: soporte."));
    preguntar
      .mockResolvedValueOnce(respuesta("", { degraded: { reason: "x", docs: [] } }))
      .mockResolvedValue(respuesta("Tres meses."));
    const { result, resumir, send } = montarChat();
    await resumir({ idExterno: "EXP-1", titulo: "Soporte" });
    await send("¿Qué plazo tiene?");
    await act(() => result.current.regenerarResumen(1));

    await act(() => result.current.reintentar());

    expect(resumirApi).toHaveBeenCalledTimes(2);
    expect(result.current.messages.map((m) => m.content)).toEqual([
      "Resume el expediente «Soporte»",
      "Objeto: soporte.",
      "¿Qué plazo tiene?",
      "Tres meses.",
    ]);
  });

  it("reintentar un resumen no repite su pregunta en el hilo", async () => {
    resumirApi.mockRejectedValueOnce(new ApiError(503, "caída")).mockResolvedValue(respuesta("Objeto: soporte."));
    const { result, resumir } = montarChat();
    await resumir({ idExterno: "EXP-1", titulo: "Soporte" });

    await act(() => result.current.reintentar());

    expect(result.current.messages.map((m) => m.content)).toEqual([
      "Resume el expediente «Soporte»",
      "Objeto: soporte.",
    ]);
  });

  it("al fallar guarda el error entero y quita el turno vacío del asistente; reset() lo limpia todo", async () => {
    // Entero, no su mensaje: el hilo saca de él el estado y el `detail` de la API.
    const rechazo = new ApiError(503, "Servicio temporalmente no disponible.", undefined, "POST /api/v1/ask");
    preguntar.mockRejectedValue(rechazo);
    const { result, send } = montarChat();

    await send("¿Falla el servidor?");

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBe(rechazo);
    expect(result.current.messages.map((m) => m.role)).toEqual(["user"]);

    act(() => result.current.reset());
    expect(result.current).toMatchObject({ messages: [], error: null, streaming: false, loading: false });
  });

  it("lo que se lanza sin ser un Error se cuenta como «Error desconocido»", async () => {
    preguntar.mockRejectedValue("string error");
    const { result, send } = montarChat();

    await send("¿Algo raro?");

    await waitFor(() => expect(result.current.error).toEqual(new Error("Error desconocido")));
  });

  it("cancelar no es un error", async () => {
    preguntar.mockRejectedValue(new DOMException("The user aborted a request.", "AbortError"));
    const { result, send } = montarChat();

    await send("Pregunta cancelada");

    expect(result.current.error).toBeNull();
  });
});

describe("useChat: resumen del expediente", () => {
  const META = {
    has_pliego_text: false,
    truncated: false,
    cached: true,
    documentos: [{ tipo: "PCAP", filename: "pcap.pdf", status: "pending" }],
  };

  it("resumir() añade el turno y emite en él el resumen con sus metadatos", async () => {
    resumirApi.mockImplementation(async ({ onToken, onResumenMeta }) => {
      onResumenMeta?.(META);
      onToken("Resumen parcial");
      return respuesta("Resumen completo", { resumenMeta: META });
    });
    const { result, resumir } = montarChat();

    await resumir({ idExterno: "EXP-1", titulo: "Mantenimiento SAP" });

    expect(resumirApi.mock.calls[0][0]).toMatchObject({ idExterno: "EXP-1", force: false });
    expect(result.current.messages).toMatchObject([
      { role: "user", content: "Resume el expediente «Mantenimiento SAP»" },
      {
        role: "assistant",
        modo: "resumen",
        content: "Resumen completo",
        resumenMeta: META,
        expedientesPedidos: ["EXP-1"],
      },
    ]);
    expect(result.current.loading).toBe(false);
  });

  it.each([
    [
      "resumir() con force e índice",
      (chat: Chat) => chat.resumir({ idExterno: "EXP-9", titulo: "T", force: true, indice: 1 }),
    ],
    ["regenerarResumen(i), sin repetir el expediente", (chat: Chat) => chat.regenerarResumen(1)],
  ])("%s reescribe ese resumen en su sitio, forzando al proveedor", async (_caso, regenerar) => {
    resumirApi.mockResolvedValueOnce(respuesta("Primero")).mockResolvedValueOnce(respuesta("Segundo"));
    const { result, resumir } = montarChat();
    await resumir({ idExterno: "EXP-9", titulo: "T" });
    const { regenerarResumen } = result.current;

    await act(() => regenerar(result.current));

    expect(resumirApi.mock.calls[1][0]).toMatchObject({ idExterno: "EXP-9", force: true });
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[1].content).toBe("Segundo");
    // Estable entre renders: los turnos del hilo van memorizados.
    expect(result.current.regenerarResumen).toBe(regenerarResumen);
  });

  it("la pregunta de después lleva el resumen en el historial", async () => {
    resumirApi.mockResolvedValue(respuesta("El objeto es soporte SAP."));
    preguntar.mockResolvedValue(respuesta("Tres años."));
    const { send, resumir } = montarChat();

    await resumir({ idExterno: "EXP-1", titulo: "T" });
    await send("¿Y el plazo?", { idsExternos: ["EXP-1"] });

    expect(preguntar.mock.calls[0][0].messages).toEqual([
      { role: "user", content: "Resume el expediente «T»" },
      { role: "assistant", content: "El objeto es soporte SAP." },
    ]);
  });

  it("si el resumen falla, queda el error y no un turno vacío", async () => {
    const rechazo = new ApiError(403, "Forbidden", undefined, "POST /api/v1/licitaciones/EXP-1/resumen");
    resumirApi.mockRejectedValue(rechazo);
    const { result, resumir } = montarChat();

    await resumir({ idExterno: "EXP-1", titulo: "T" });

    expect(result.current.error).toBe(rechazo);
    expect(result.current.messages.map((m) => m.role)).toEqual(["user"]);
  });

  it("si «Regenerar» falla a medias, vuelve el resumen que había", async () => {
    resumirApi.mockResolvedValueOnce(respuesta("Primero")).mockImplementationOnce(async ({ onToken }) => {
      onToken("Segundo a med");
      throw new Error("se cortó");
    });
    const { result, resumir } = montarChat();
    await resumir({ idExterno: "EXP-1", titulo: "T" });

    await act(() => result.current.regenerarResumen(1));

    expect(result.current.error?.message).toBe("se cortó");
    expect(result.current.messages).toHaveLength(2);
    expect(result.current.messages[1].content).toBe("Primero");
  });
});

describe("useAskModels", () => {
  it("lee la lista de modelos, y un 5xx queda en error y se vuelve a pedir", async () => {
    // Con `staleTime: Infinity`, guardar el fallo como `[]` vaciaba el selector hasta recargar.
    let caida = true;
    const fetchMock = servir(() =>
      caida ? respuestaApi(500, { detail: "boom" }) : { default: "gpt-4", models: ["gpt-4", "gpt-3.5"] },
    );
    const { result } = montar(() => useAskModels());

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.data).toBeUndefined();

    caida = false;
    await act(async () => void (await result.current.refetch()));
    await waitFor(() => expect(result.current.data).toEqual(["gpt-4", "gpt-3.5"]));
    expect(pedidas(fetchMock)[0]).toBe("GET /api/v1/ask/models");
  });
});
