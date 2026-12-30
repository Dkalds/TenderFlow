import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

import { registrarEvento } from "@/lib/analytics";
import { ApiError, esAborto, mensajePorEstado } from "@/lib/api-client";
import { streamAsk, streamResumen, type AskParams, type AskStreamResult } from "@/lib/ask-stream";
import { apiResponde, cuerpoEnviado } from "@/test/respuesta-api";

const DONE = "data: [DONE]\n\n";
const evento = (datos: unknown) => `data: ${JSON.stringify(datos)}\n\n`;

const respuestaSse = (body: ReadableStream<Uint8Array>) =>
  new Response(body, { headers: { "content-type": "text/event-stream" } });

/** Dobla `fetch`: cada llamada recibe un stream SSE que emite exactamente esos chunks. */
function sseResponde(...chunks: string[]) {
  const fetchMock = vi.fn<typeof fetch>(async () =>
    respuestaSse(
      new ReadableStream({
        start(controller) {
          for (const chunk of chunks) controller.enqueue(new TextEncoder().encode(chunk));
          controller.close();
        },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** `streamAsk` con la pregunta «q», y lo que se fue entregando. */
async function preguntar(params: Partial<AskParams> = {}) {
  const tokens: string[] = [];
  const resultado = await streamAsk({ question: "q", onToken: (acc) => tokens.push(acc), ...params });
  return { ...resultado, tokens };
}

const resumir = (params: Partial<Parameters<typeof streamResumen>[0]> = {}) =>
  streamResumen({ idExterno: "EXP-1", onToken: vi.fn(), ...params });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

describe("lectura del stream", () => {
  // Con el cuerpo entero encolado todo cae en un frame: una sola entrega.
  it.each([
    [
      "acumula el texto y para en [DONE]",
      [evento({ text: "Hola " }), evento({ text: "mundo" }), DONE, evento({ text: "tarde" })],
      "Hola mundo",
    ],
    ["reensambla un evento partido entre dos chunks de red", ['data: {"text": "Ho', 'la mundo"}\n\n'], "Hola mundo"],
    ["procesa varios eventos de un solo chunk", ['data: {"text": "a"}\ndata: {"text": "b"}\n'], "ab"],
    ["acumula como texto crudo una línea que no es JSON", ["data: texto sin json\n\n"], "texto sin json"],
    [
      "ignora líneas vacías y sin el prefijo `data: `",
      ["\n", ": heartbeat\n", "event: message\n", 'data: {"text": "ok"}\n\n'],
      "ok",
    ],
    ["no entrega nada con un evento sin `text`", ['data: {"text": ""}\n', 'data: {"otro": 1}\n'], ""],
    ["termina limpio si se cierra sin [DONE]", ['data: {"text": "cortado"}\n'], "cortado"],
    ["descarta un fragmento incompleto al cerrarse", ['data: {"text": "ok"}\n', 'data: {"text": "a medi'], "ok"],
  ])("%s", async (_caso, chunks, answer) => {
    sseResponde(...chunks);
    expect(await preguntar()).toMatchObject({
      answer,
      tokens: answer ? [answer] : [],
      fuentes: [],
      degraded: null,
    });
  });

  const fuentes = [
    {
      id_externo: "EXP-1",
      titulo: "T",
      chunks: [{ chunk_index: 0, texto: "frag", tipo: "legal", filename: "PCAP.pdf" }],
    },
  ];
  const meta = { has_pliego_text: true, truncated: false, cached: true, documentos: [] };
  const alcance = { contexto: "general", id_externo: "EXP-1" };

  it.each([
    ["fuentes_documentos", { fuentes_documentos: fuentes }, "onFuentes", "fuentes", fuentes],
    [
      "degraded",
      { degraded: true, reason: "provider_error", docs: [{ id_externo: "L1" }] },
      "onDegraded",
      "degraded",
      { reason: "provider_error", docs: [{ id_externo: "L1" }] },
    ],
    ["degraded sin reason ni docs", { degraded: true }, "onDegraded", "degraded", { reason: "unknown", docs: [] }],
    [
      "degraded con docs que no son lista",
      { degraded: true, reason: "x", docs: "nope" },
      "onDegraded",
      "degraded",
      { reason: "x", docs: [] },
    ],
    ["resumen_meta", { resumen_meta: meta }, "onResumenMeta", "resumenMeta", meta],
    ["ask_meta", { ask_meta: alcance }, "onAskMeta", "askMeta", alcance],
  ] satisfies [string, unknown, keyof AskParams, keyof AskStreamResult, unknown][])(
    "%s llega a su callback y al resultado",
    async (_caso, datos, callback, campo, esperado) => {
      sseResponde(evento(datos), evento({ text: "respuesta" }), DONE);
      const recibir = vi.fn();

      const resultado = await preguntar({ [callback]: recibir });

      expect(resultado[campo]).toEqual(esperado);
      expect(recibir.mock.calls).toEqual([[esperado]]);
      expect(resultado.answer).toBe("respuesta");
    },
  );

  it("los callbacks opcionales pueden faltar sin romper el parseo", async () => {
    sseResponde(evento({ fuentes_documentos: fuentes }), evento({ degraded: true }), evento({ resumen_meta: meta }));
    expect(await preguntar()).toMatchObject({
      answer: "",
      fuentes,
      degraded: { reason: "unknown" },
      resumenMeta: meta,
    });
  });

  it.each([
    ["`answer`", { answer: "respuesta completa" }, "respuesta completa"],
    ["`text` como alias", { text: "por text" }, "por text"],
    ["un texto explícito si no trae respuesta", {}, "Sin respuesta disponible."],
  ])("si la respuesta es JSON y no SSE entrega de una vez %s", async (_caso, cuerpo, answer) => {
    apiResponde(200, cuerpo);
    expect(await preguntar()).toMatchObject({ answer, tokens: [answer] });
  });
});

describe("la petición", () => {
  it("lleva la pregunta con su hilo, sus expedientes, sus ajustes y la organización activa (C2.9)", async () => {
    const fetchMock = sseResponde(DONE);
    const messages: AskParams["messages"] = [
      { role: "user", content: "primera" },
      { role: "assistant", content: "respuesta" },
    ];
    const extras = {
      ccaa: ["Galicia", "Madrid"],
      tecnologia: ["SAP"],
      fecha_desde: "2026-01-01",
      fecha_hasta: "2026-06-30",
    };
    const { signal } = new AbortController();

    await preguntar({ messages, idsExternos: ["A", "B", "C"], topK: 3, extras, organizationId: 7, signal });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/ask?organization_id=7");
    expect(init?.credentials).toBe("include");
    expect(init?.signal).toBe(signal);
    expect(cuerpoEnviado(fetchMock)).toEqual({
      question: "q",
      messages,
      ids_externos: ["A", "B", "C"],
      top_k: 3,
      ...extras,
    });
  });

  it("omite lo que no se pide: hilo, expedientes, modelo vacío y organización", async () => {
    const fetchMock = sseResponde(DONE);
    await preguntar({ idsExternos: [], model: "", organizationId: null });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/ask");
    expect(cuerpoEnviado(fetchMock)).toEqual({ question: "q", top_k: 10 });
  });

  it("la del resumen escapa el expediente, y `force` y la organización solo viajan si se piden", async () => {
    const fetchMock = sseResponde(DONE);
    await resumir({ idExterno: "EXP/RARO 1" });
    await resumir({ organizationId: 7, force: true });

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/v1/licitaciones/EXP%2FRARO%201/resumen",
      "/api/v1/licitaciones/EXP-1/resumen?organization_id=7",
    ]);
    expect(cuerpoEnviado(fetchMock)).toEqual({});
    expect(cuerpoEnviado(fetchMock, 1)).toEqual({ force: true });
  });

  it("el resumen entrega su texto y sus metadatos", async () => {
    const meta = {
      has_pliego_text: false,
      truncated: false,
      documentos: [{ tipo: "legal", filename: "PCAP.pdf", status: "pending" }],
    };
    sseResponde(evento({ resumen_meta: meta }), evento({ text: "## Qué se licita" }), DONE);
    const onResumenMeta = vi.fn();

    const resultado = await resumir({ onResumenMeta });

    expect(resultado).toMatchObject({ resumenMeta: meta, answer: "## Qué se licita" });
    expect(onResumenMeta).toHaveBeenCalledWith(meta);
  });

  it.each([
    ["la pregunta", preguntar],
    ["el resumen", resumir],
  ])("%s lleva el token CSRF de la cookie", async (_caso, llamar) => {
    vi.spyOn(document, "cookie", "get").mockReturnValue("csrf_token=mytoken");
    const fetchMock = sseResponde(DONE);
    await llamar();
    expect(fetchMock.mock.calls[0][1]?.headers).toMatchObject({ "X-CSRF-Token": "mytoken" });
  });
});

describe("rechazo del servidor", () => {
  it.each([
    {
      caso: "el resumen",
      llamar: resumir,
      status: 403,
      detail: "CSRF token mismatch",
      ruta: "POST /api/v1/licitaciones/EXP-1/resumen",
      uso: { modo: "resumen", ambito: "licitacion" },
    },
    {
      // Mismo estado que el rate-limit: solo el `detail` y el `type` lo distinguen.
      caso: "la pregunta",
      llamar: preguntar,
      status: 429,
      detail: "Presupuesto LLM daily de tu cuenta agotado (1.0000 USD >= 1.0000 USD).",
      ruta: "POST /api/v1/ask",
      uso: { modo: "pregunta", ambito: "corpus" },
    },
  ])("$caso conserva el `detail` y el `type`, y cuenta como error", async ({ llamar, status, detail, ruta, uso }) => {
    const type = "https://licitaciones-sap/errors/algo";
    apiResponde(status, { type, title: "Titulo", status, detail });

    const error = await llamar().catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status, message: detail, tipo: type, ruta });
    expect(registrarEvento).toHaveBeenCalledWith("asistente_usado", { ...uso, resultado: "error" });
  });

  it("sin cuerpo que leer (un corte del proxy), queda el mensaje de reserva del estado", async () => {
    vi.stubGlobal("fetch", async () => new Response("<html>Bad Gateway</html>", { status: 502 }));
    const error = await preguntar().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 502, message: mensajePorEstado(502), tipo: undefined });
  });

  it("un 401 no redirige a /login: el fallo se queda en el panel, con su motivo", async () => {
    const location = { href: "", pathname: "/detalle", search: "?lic=EXP-1" };
    vi.stubGlobal("window", { ...globalThis.window, location });
    apiResponde(401, { detail: "Authentication required." });

    await expect(resumir()).rejects.toMatchObject({ status: 401, message: "Authentication required." });
    expect(location.href).toBe("");
  });

  it("si se aborta mientras se lee el cuerpo del error, gana la cancelación", async () => {
    const controller = new AbortController();
    const json = () => {
      controller.abort();
      return Promise.reject(new DOMException("The operation was aborted.", "AbortError"));
    };
    vi.stubGlobal("fetch", async () => ({ ok: false, status: 503, json }));

    const error = await preguntar({ signal: controller.signal }).catch((e: unknown) => e);

    expect(esAborto(error)).toBe(true);
    expect(error).not.toBeInstanceOf(ApiError);
  });
});

describe("telemetría asistente_usado", () => {
  // Comparación exacta: ni la pregunta ni la licitación viajan en el evento.
  it.each([
    ["con síntesis es uso que sirvió", { text: "ok" }, preguntar, "pregunta", "corpus", "ok", {}],
    ["degradada es uso que no sirvió", { degraded: true }, preguntar, "pregunta", "corpus", "degradado", {}],
    [
      "sobre una licitación no es sobre el corpus",
      { text: "ok" },
      () => preguntar({ question: "¿cuánto paga el Ayuntamiento de X?", idsExternos: ["EXP-SECRETO"] }),
      "pregunta",
      "licitacion",
      "ok",
      { n_expedientes: "1" },
    ],
    [
      "cruzada cuenta los expedientes (F2.8)",
      { text: "ok" },
      () => preguntar({ idsExternos: ["A", "B", "C"] }),
      "pregunta",
      "licitacion",
      "ok",
      { n_expedientes: "3" },
    ],
    ["de un resumen degradado", { degraded: true }, resumir, "resumen", "licitacion", "degradado", {}],
  ])("una respuesta %s", async (_caso, datos, llamar, modo, ambito, resultado, conteo) => {
    sseResponde(evento(datos), DONE);
    await llamar();
    expect(vi.mocked(registrarEvento).mock.calls).toEqual([
      ["asistente_usado", { modo, ambito, resultado, ...conteo }],
    ]);
  });

  it("un abort del usuario no es un fallo del asistente: no emite nada", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new DOMException("The user aborted a request.", "AbortError")));
    await expect(preguntar()).rejects.toThrow("The user aborted a request.");
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});

/** Con `requestAnimationFrame` en manos del test y un cuerpo al que se empuja texto cuando interesa. */
describe("onToken por frame", () => {
  const frames = new Map<number, FrameRequestCallback>();

  function pintarFrame() {
    const lote = [...frames.values()];
    frames.clear();
    for (const cb of lote) cb(performance.now());
  }

  beforeEach(() => {
    frames.clear();
    let siguiente = 1;
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      frames.set(siguiente, cb);
      return siguiente++;
    });
    vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
  });

  /** Una pregunta en curso cuyo stream maneja el test; `entregado` es lo que recibió `onToken`. */
  function enCurso(params: Partial<AskParams> = {}) {
    let stream!: ReadableStreamDefaultController<Uint8Array>;
    const response = respuestaSse(
      new ReadableStream({
        start(c) {
          stream = c;
        },
      }),
    );
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response));
    const entregado: string[] = [];
    return {
      respuesta: streamAsk({ question: "q", onToken: (acc) => entregado.push(acc), ...params }),
      entregado,
      emitir: (linea: string) => stream.enqueue(new TextEncoder().encode(linea)),
      romper: (error: unknown) => stream.error(error),
    };
  }

  /** Deja que el lector consuma lo encolado (todo son microtareas). */
  const leido = () => new Promise((resolve) => setTimeout(resolve, 0));

  it("agrupa los tokens de un mismo frame y entrega el acumulado", async () => {
    const { respuesta, entregado, emitir } = enCurso();

    emitir(evento({ text: "Ho" }));
    emitir(evento({ text: "la" }));
    await leido();
    expect(entregado).toEqual([]);
    expect(frames.size).toBe(1);

    pintarFrame();
    expect(entregado).toEqual(["Hola"]);

    emitir(evento({ text: " mun" }));
    await leido();
    pintarFrame();
    expect(entregado).toEqual(["Hola", "Hola mun"]);

    // Lo pendiente al cerrar sale sin esperar al frame, y el frame programado se cancela.
    emitir(evento({ text: "do" }));
    emitir(DONE);
    expect((await respuesta).answer).toBe("Hola mundo");
    expect(entregado).toEqual(["Hola", "Hola mun", "Hola mundo"]);
    expect(frames.size).toBe(0);
  });

  it("un evento de metadatos sale después del texto que lo precedía", async () => {
    const orden: string[] = [];
    const { respuesta, emitir } = enCurso({
      onToken: (acc) => orden.push(`texto:${acc}`),
      onFuentes: () => orden.push("fuentes"),
    });

    emitir(evento({ text: "respuesta" }));
    emitir(evento({ fuentes_documentos: [] }));
    emitir(DONE);
    await respuesta;

    expect(orden).toEqual(["texto:respuesta", "fuentes"]);
  });

  it("tras un abort no se entrega el texto pendiente, ni aunque el frame llegue a pintarse", async () => {
    const abort = new AbortController();
    const { respuesta, entregado, emitir, romper } = enCurso({ signal: abort.signal });

    emitir(evento({ text: "texto viejo" }));
    await leido();
    abort.abort();
    // El frame puede pintarse antes de que el lector se entere del abort.
    pintarFrame();
    expect(entregado).toEqual([]);

    romper(new DOMException("The user aborted a request.", "AbortError"));
    await expect(respuesta).rejects.toThrow("The user aborted a request.");
    expect(entregado).toEqual([]);
    expect(frames.size).toBe(0);
  });

  it("un corte de red entrega lo que ya había llegado, rechaza y no cuenta como uso", async () => {
    const { respuesta, entregado, emitir, romper } = enCurso();

    emitir(evento({ text: "El plazo termina el" }));
    await leido();
    romper(new Error("network error"));

    await expect(respuesta).rejects.toThrow("network error");
    expect(entregado).toEqual(["El plazo termina el"]);
    expect(frames.size).toBe(0);
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});
