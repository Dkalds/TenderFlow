/**
 * El hilo mientras una respuesta se emite (`chat-thread.tsx`,
 * `markdown-answer.tsx`) y los pulgares que cuelgan de cada turno.
 *
 * `react-markdown` se dobla por un componente que anota qué texto le llega: cada
 * anotación es un parseo, que es el coste por frame del streaming.
 */
import type { ComponentProps, ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ChatTurn } from "@/hooks/use-ask";
import { conProveedores } from "@/test/proveedores";

const { parseados, apiMutate, registrarEvento } = vi.hoisted(() => ({
  parseados: [] as string[],
  apiMutate: vi.fn(),
  registrarEvento: vi.fn(),
}));

vi.mock("react-markdown", () => ({
  default: ({ children }: { children: string }) => {
    parseados.push(children);
    return <p>{children}</p>;
  },
}));
// Solo se dobla la mutación del voto: `ApiError` y los mensajes por estado son
// los de verdad, que es con lo que el hilo decide qué enseñar de un fallo.
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiMutate,
}));
vi.mock("@/lib/analytics", () => ({ registrarEvento }));

import { ChatThread, detalleDeFalloIA, mensajeDeFalloIA } from "@/components/chat-thread";
import { FeedbackButtons } from "@/components/feedback-buttons";
import { ApiError, MENSAJE_SIN_CONEXION, mensajePorEstado } from "@/lib/api-client";
import { TIPO_IA_APAGADA } from "@/lib/query-feedback";
import { toast } from "@/lib/toast";

const yo = (content: string): ChatTurn => ({ role: "user", content });
const asistente = (content: string, extra: Partial<ChatTurn> = {}): ChatTurn => ({
  role: "assistant",
  content,
  ...extra,
});
const pregunta1 = yo("¿Qué plazo tiene?");
const respuesta1 = asistente("Tres meses.");
const pregunta2 = yo("¿Y la garantía?");

const hilo = (messages: ChatTurn[], streaming = true, props: Partial<ComponentProps<typeof ChatThread>> = {}) => (
  <ChatThread messages={messages} streaming={streaming} loading={streaming} error={null} {...props} />
);
const pintar = (ui: ReactElement) => render(ui, { wrapper: conProveedores() });
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  parseados.length = 0;
  apiMutate.mockReset().mockResolvedValue({});
});

describe("ChatThread mientras se emite una respuesta", () => {
  it("solo vuelve a parsear el turno cuyo texto cambió", () => {
    const { rerender } = pintar(hilo([pregunta1, respuesta1, pregunta2, asistente("Un")]));
    expect(parseados).toEqual(["Tres meses.", "Un"]);

    // Lo que hace `useChat` con cada token: un objeto nuevo solo para el último turno.
    rerender(hilo([pregunta1, respuesta1, pregunta2, asistente("Un 5 %")]));
    rerender(hilo([pregunta1, respuesta1, pregunta2, asistente("Un 5 % del importe")]));

    expect(parseados).toEqual(["Tres meses.", "Un", "Un 5 %", "Un 5 % del importe"]);
    expect(screen.getByText("Un 5 % del importe")).toBeInTheDocument();
  });

  it("al cerrar el stream el último turno gana sus pulgares y el aviso de generado, sin reparsear", () => {
    // F07 (ADR-014): lo que escribe el modelo no es un dato del expediente.
    const turnos = [pregunta1, respuesta1, pregunta2, asistente("Un 5 %")];
    const { rerender } = pintar(hilo(turnos));
    expect(screen.getAllByRole("group", { name: "¿Te ha servido?" })).toHaveLength(1);
    expect(screen.getAllByText(/^Generado automáticamente/)).toHaveLength(1);
    parseados.length = 0;

    rerender(hilo(turnos, false));

    expect(screen.getAllByRole("group", { name: "¿Te ha servido?" })).toHaveLength(2);
    expect(screen.getAllByText("Generado automáticamente · revisa los pliegos citados")).toHaveLength(2);
    expect(parseados).toEqual([]);
  });

  describe("scroll", () => {
    const frames = new Map<number, FrameRequestCallback>();
    let scroll: ReturnType<typeof vi.spyOn>;
    const pintarFrames = () => {
      for (const cb of frames.values()) cb(performance.now());
      frames.clear();
    };

    beforeEach(() => {
      let siguiente = 1;
      frames.clear();
      vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
        frames.set(siguiente, cb);
        return siguiente++;
      });
      vi.stubGlobal("cancelAnimationFrame", (id: number) => frames.delete(id));
      scroll = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(() => {});
    });

    it("pide como mucho uno por frame", () => {
      const { rerender } = pintar(hilo([pregunta1, asistente("Tr")]));
      rerender(hilo([pregunta1, asistente("Tres")]));
      rerender(hilo([pregunta1, asistente("Tres me")]));
      // Tres cambios antes de pintar: queda un único scroll programado.
      expect(scroll).not.toHaveBeenCalled();
      expect(frames.size).toBe(1);

      pintarFrames();
      expect(scroll).toHaveBeenCalledTimes(1);
    });

    it("no arrastra hacia abajo a quien subió más de 120 px, pero sí al enviar un turno nuevo", () => {
      const enCaja = (messages: ChatTurn[]) => <div data-testid="caja">{hilo(messages)}</div>;
      const { rerender } = pintar(enCaja([pregunta1, asistente("Inicio")]));
      const caja = screen.getByTestId("caja");
      caja.style.overflowY = "auto";
      // A 500 px del final.
      for (const [medida, value] of Object.entries({ scrollHeight: 1000, clientHeight: 400, scrollTop: 100 })) {
        Object.defineProperty(caja, medida, { value, writable: true, configurable: true });
      }
      frames.clear();

      rerender(enCaja([pregunta1, asistente("Inicio y continuación")]));
      pintarFrames();
      expect(scroll).not.toHaveBeenCalled();

      rerender(enCaja([pregunta1, asistente("Inicio y continuación"), pregunta2, asistente("")]));
      pintarFrames();
      expect(scroll).toHaveBeenCalledTimes(1);
    });
  });
});

describe("de dónde salió cada respuesta", () => {
  it("distingue los fragmentos incluidos de lo pendiente y de las citas", () => {
    const documento = { id_externo: "A", tipo: "legal", status: "extracted", fragmentos: 4, vectores: 2, incluidos: 1 };
    const vacio = { status: "pending", fragmentos: 0, vectores: 0, incluidos: 0 };
    const cobertura = [
      { ...documento, documento_id: 1, filename: "PCAP.pdf" },
      { ...documento, documento_id: 2, filename: "PPT.pdf", vectores: 0 },
      { ...documento, ...vacio, documento_id: 3, filename: "Anexo.pdf" },
    ];
    pintar(hilo([pregunta1, asistente("Tres meses.", { askMeta: { contexto: "licitacion", cobertura } })], false));
    fireEvent.click(screen.getByText("Cobertura parcial de los pliegos"));

    const fila = (nombre: RegExp) => screen.getByText(nombre).closest("li");
    expect(fila(/A · PCAP.pdf/)).toHaveTextContent("búsqueda por significado en 2 de 4");
    expect(fila(/A · PPT.pdf/)).toHaveTextContent("1 fragmento incluido · solo búsqueda por texto");
    expect(fila(/A · Anexo.pdf/)).toHaveTextContent("pendiente");
    expect(screen.queryByText(/Citado del pliego/)).not.toBeInTheDocument();
  });

  it("solo avisa el turno pedido sobre un expediente que no se pudo cargar, y cada uno remite a lo suyo", () => {
    // El alcance cambia de un turno a otro: lo que se esperaba va en cada turno, no en el hilo.
    const expedientesPedidos = ["EXP-1"];
    const sobreTodo = asistente("Hay doce.", { askMeta: { contexto: "general", id_externo: null } });
    const sinCargar = asistente("No lo sé.", {
      askMeta: { contexto: "general", id_externo: "EXP-1" },
      expedientesPedidos,
    });
    const cargado = asistente("Tres meses.", {
      askMeta: { contexto: "licitacion", id_externo: "EXP-1" },
      expedientesPedidos,
    });
    const { rerender } = pintar(hilo([pregunta1, sobreTodo, pregunta2, sinCargar], false));

    expect(screen.getAllByText("Respuesta sin el contexto de este expediente")).toHaveLength(1);
    expect(screen.getByText("Generado automáticamente · revisa los pliegos citados")).toBeInTheDocument();
    expect(screen.getByText("Generado automáticamente · revisa el pliego")).toBeInTheDocument();

    rerender(hilo([pregunta1, cargado], false));
    expect(screen.queryByText("Respuesta sin el contexto de este expediente")).toBeNull();
  });

  it("si buscar en las licitaciones falló, lo dice: no es que no cubran la pregunta", () => {
    const general = { contexto: "general", id_externo: null } as const;
    const sinContexto = asistente("En general…", { askMeta: { ...general, recuperacion_fallida: true } });
    pintar(hilo([pregunta1, sinContexto, pregunta2, asistente("Hay doce.", { askMeta: general })], false));

    expect(screen.getAllByText("No se pudo buscar en las licitaciones")).toHaveLength(1);
  });
});

describe("fallo de una llamada del asistente", () => {
  const deApi = (status: number, detail: string) => new ApiError(status, detail, undefined, "POST /api/v1/ask");
  const csrf = deApi(403, "CSRF token mismatch");
  const presupuesto = deApi(429, "Presupuesto LLM daily global agotado (1.0000 USD >= 1.0000 USD).");
  const sinRed = new TypeError("Failed to fetch");

  it("el mensaje es el humano del estado, nunca el `detail` crudo de la API", () => {
    expect(mensajeDeFalloIA(csrf)).toBe(mensajePorEstado(403));
    expect(mensajeDeFalloIA(presupuesto)).toBe(mensajePorEstado(429));
    expect(mensajeDeFalloIA(sinRed)).toBe(MENSAJE_SIN_CONEXION);
    expect(mensajeDeFalloIA(new Error("boom"))).toBe(
      "El asistente no pudo responder. Vuelve a intentarlo en unos segundos.",
    );
  });

  it("con la IA apagada dice quién la apagó, no «demasiadas peticiones»", () => {
    const apagada = "La IA está apagada por el administrador de la plataforma.";
    expect(mensajeDeFalloIA(new ApiError(429, apagada, TIPO_IA_APAGADA))).toBe(apagada);
  });

  it("el detalle técnico lleva estado, ruta y el `detail` que mandó la API", () => {
    expect(detalleDeFalloIA(csrf)).toBe("403 · POST /api/v1/ask — CSRF token mismatch");
    expect(detalleDeFalloIA(presupuesto)).toBe(
      "429 · POST /api/v1/ask — Presupuesto LLM daily global agotado (1.0000 USD >= 1.0000 USD).",
    );
    // Sin `detail` de la API el mensaje del error ya es el que se enseña: no se repite.
    expect(detalleDeFalloIA(deApi(503, mensajePorEstado(503)))).toBe("503 · POST /api/v1/ask");
    expect(detalleDeFalloIA(sinRed)).toBe("Failed to fetch");
  });

  it("el hilo enseña el mensaje humano y deja el motivo de la API plegado", () => {
    pintar(hilo([pregunta1], false, { error: csrf }));

    expect(screen.getByRole("alert")).toHaveTextContent("No tienes permiso para ver esto.");
    const plegado = screen.getByText("Detalle técnico").closest("details");
    expect(plegado).not.toHaveAttribute("open");
    // El motivo crudo sale una sola vez, y dentro del plegado.
    expect(screen.getByText(/403 · POST \/api\/v1\/ask — CSRF token mismatch/).closest("details")).toBe(plegado);
  });
});

describe("pulgares", () => {
  const RUTA = "/api/v1/feedback/asistente";

  it("vota una sola vez y manda el voto con la pregunta", async () => {
    pintar(<FeedbackButtons modo="pregunta" pregunta=" ¿Qué plazo tiene? " />);
    pulsar("Respuesta útil");

    expect(screen.getByText("Gracias por tu valoración.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Respuesta no útil" })).toBeNull();
    expect(registrarEvento).toHaveBeenCalledWith("asistente_feedback", { modo: "pregunta", util: "si" });
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledExactlyOnceWith("POST", RUTA, {
        pregunta: "¿Qué plazo tiene?",
        modo: "pregunta",
        voto: "si",
        licitacion_id: undefined,
      }),
    );
  });

  it("sin pregunta (resumen, ficha) manda la etiqueta del modo", async () => {
    pintar(<FeedbackButtons modo="ficha" licitacionId="EXP-1" />);
    pulsar("Respuesta no útil");

    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", RUTA, {
        pregunta: "[ficha]",
        modo: "ficha",
        voto: "no",
        licitacion_id: "EXP-1",
      }),
    );
  });

  it("un fallo al guardar el voto no sale en pantalla, ni por el aviso global de mutaciones", async () => {
    apiMutate.mockRejectedValue(new Error("tabla caída"));
    const avisoDeError = vi.spyOn(toast, "error");
    pintar(<FeedbackButtons modo="pregunta" pregunta="¿Plazo?" />);
    pulsar("Respuesta útil");

    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(1));
    await new Promise((resolver) => setTimeout(resolver, 0));
    expect(avisoDeError).not.toHaveBeenCalled();
    expect(screen.getByText("Gracias por tu valoración.")).toBeInTheDocument();
  });

  it("una comparación no se atribuye a uno solo de sus expedientes", async () => {
    pintar(hilo([pregunta1, { ...respuesta1, expedientesPedidos: ["EXP-1", "EXP-2"] }], false));
    pulsar("Respuesta no útil");

    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith(
        "POST",
        RUTA,
        expect.objectContaining({ modo: "pregunta", licitacion_id: undefined }),
      ),
    );
  });
});

describe("un turno de resumen", () => {
  const onRegenerarResumen = vi.fn();
  function pintarResumen(streaming: boolean) {
    const resumen = asistente("Objeto: soporte SAP.", {
      modo: "resumen",
      expedientesPedidos: ["EXP-1"],
      resumenMeta: {
        has_pliego_text: false,
        truncated: false,
        cached: true,
        documentos: [{ tipo: "PCAP", filename: "pcap.pdf", status: "pending" }],
      },
    });
    pintar(hilo([yo("Resume el expediente «Soporte»"), resumen], streaming, { onRegenerarResumen }));
  }

  it("dice que no hubo pliego, el estado de cada documento y que viene guardado, y se puede regenerar", () => {
    pintarResumen(false);

    expect(screen.getByText(/Resumen basado solo en los datos del anuncio/)).toBeInTheDocument();
    expect(screen.getByText("pcap.pdf · pendiente")).toBeInTheDocument();
    expect(screen.getByText("Resumen guardado de una generación anterior.")).toBeInTheDocument();
    pulsar("Regenerar");
    expect(onRegenerarResumen).toHaveBeenCalledWith(1);
  });

  it("vota como resumen, no como pregunta, y dice de qué expediente", async () => {
    pintarResumen(false);
    pulsar("Respuesta útil");

    expect(registrarEvento).toHaveBeenCalledWith("asistente_feedback", expect.objectContaining({ modo: "resumen" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith(
        "POST",
        "/api/v1/feedback/asistente",
        expect.objectContaining({ modo: "resumen", licitacion_id: "EXP-1" }),
      ),
    );
  });

  it("mientras se emite no hay ni Regenerar ni pulgares", () => {
    pintarResumen(true);
    expect(screen.queryByRole("button", { name: "Regenerar" })).toBeNull();
    expect(screen.queryAllByRole("button", { name: /útil/ })).toHaveLength(0);
  });
});
