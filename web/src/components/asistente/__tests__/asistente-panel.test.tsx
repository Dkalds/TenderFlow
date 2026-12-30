/**
 * El asistente único y la barra del Resumen que lo abre. `useChat` va doblado
 * (el estado del hilo, sin red) y el almacén es el de verdad: es el contrato
 * entre las entradas y el panel.
 */
import { describe, it, expect, vi, beforeAll, beforeEach } from "vitest";
import { act, render, screen, fireEvent } from "@testing-library/react";
import * as React from "react";
import type { ChatTurn } from "@/hooks/use-ask";
import { ApiError } from "@/lib/api-client";
import { useAsistente } from "@/lib/asistente-store";

const chatInicial = {
  messages: [] as ChatTurn[],
  streaming: false,
  loading: false,
  error: null as Error | null,
  send: vi.fn(),
  resumir: vi.fn(),
  regenerarResumen: vi.fn(),
  stop: vi.fn(),
  reset: vi.fn(),
};
let chatState = chatInicial;
const { send, resumir, regenerarResumen, stop, reset } = chatInicial;

vi.mock("@/hooks/use-ask", () => ({ useChat: () => chatState }));
// Los pulgares de cada turno votan con una mutación; su envío lo prueba `chat-thread.test.tsx`.
vi.mock("@/hooks/use-feedback", () => ({ useVotoAsistente: () => ({ mutate: vi.fn() }) }));
// Radix Sheet sin portal ni trampa de foco.
vi.mock("@/components/ui/sheet", () => {
  const Hijos = ({ children }: { children: React.ReactNode }) => <div>{children}</div>;
  return {
    Sheet: ({ children, open, modal }: { children: React.ReactNode; open: boolean; modal?: boolean }) =>
      open ? (
        <div data-testid="sheet" data-modal={String(modal)}>
          {children}
        </div>
      ) : null,
    SheetContent: Hijos,
    SheetHeader: Hijos,
    SheetTitle: Hijos,
    SheetDescription: Hijos,
  };
});

import { AsistentePanel } from "@/components/asistente/asistente-panel";
import { BarraAsistente } from "@/components/asistente/barra-asistente";

/** El hilo entra por `next/dynamic` y arrastra react-markdown: con la máquina cargada pasa de 5 s. */
const ESPERA_HILO = { timeout: 15_000 };

const EXPEDIENTE = { id: "EXP-1", titulo: "Mantenimiento SAP del Ayuntamiento" };
const QUITAR = { name: `Quitar ${EXPEDIENTE.titulo} del asistente` };
const EJEMPLO = "¿Qué es un PCAP y qué contiene?";

beforeAll(async () => {
  await import("@/components/chat-thread");
}, 120_000);

beforeEach(() => {
  vi.clearAllMocks();
  chatState = chatInicial;
  useAsistente.getState().reiniciar();
});

type Apertura = Parameters<ReturnType<typeof useAsistente.getState>["abrir"]>[0];
const abrir = (apertura: Apertura) => act(() => useAsistente.getState().abrir(apertura));
const abrirFicha = () => abrir({ contexto: { expedientes: [EXPEDIENTE], origen: "ficha" } });

/** El hilo con una pregunta y su respuesta. */
function conTurno(respuesta: Partial<ChatTurn>, estado: Partial<typeof chatInicial> = {}) {
  const messages: ChatTurn[] = [
    { role: "user", content: "la pregunta" },
    { role: "assistant", content: "", ...respuesta },
  ];
  chatState = { ...chatInicial, messages, ...estado };
}

function escribir(placeholder: string, value: string) {
  const input = screen.getByPlaceholderText<HTMLInputElement>(placeholder);
  fireEvent.change(input, { target: { value } });
  return input;
}
const enviar = () => fireEvent.click(screen.getByRole("button", { name: /Enviar/i }));

describe("AsistentePanel", { timeout: 30_000 }, () => {
  beforeEach(() => useAsistente.setState({ abierto: true }));

  it("cerrado no pinta nada", () => {
    useAsistente.setState({ abierto: false });
    render(<AsistentePanel />);
    expect(screen.queryByText("Asistente")).not.toBeInTheDocument();
  });

  it("sin contexto pregunta sobre todas las licitaciones, con ejemplos generales y sin preguntar nada solo", () => {
    render(<AsistentePanel />);
    // No es modal: la pantalla de detrás se sigue usando.
    expect(screen.getByTestId("sheet")).toHaveAttribute("data-modal", "false");
    // El título nombra la IA sin adornarla.
    expect(screen.getByText("Asistente").querySelector("svg")).toBeNull();
    expect(screen.getByText("todas las licitaciones")).toBeInTheDocument();
    expect(screen.getByText("Preguntas de ejemplo")).toBeInTheDocument();
    expect(screen.getByText("¿Cuáles son las licitaciones más recientes?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resumir el expediente" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Enviar/i })).toBeDisabled();
    expect(send).not.toHaveBeenCalled();
  });

  it("envía lo escrito con su alcance —vacío: todas— y limpia la caja", () => {
    render(<AsistentePanel />);
    const input = escribir("Escribe una pregunta…", "¿Qué licitaciones hay?");
    enviar();
    expect(send).toHaveBeenCalledWith("¿Qué licitaciones hay?", { idsExternos: [] });
    expect(input).toHaveValue("");
  });

  it("abierto desde una ficha responde sobre su expediente y ofrece su resumen", () => {
    abrirFicha();
    render(<AsistentePanel />);

    expect(screen.getByRole("button", QUITAR)).toBeInTheDocument();
    expect(screen.getByText("¿Cuáles son los criterios de adjudicación?")).toBeInTheDocument();

    // Con Intro, que envía igual que el botón.
    fireEvent.submit(escribir("Pregunta sobre esta licitación y sus pliegos…", "¿Plazo?").closest("form")!);
    expect(send).toHaveBeenCalledWith("¿Plazo?", { idsExternos: ["EXP-1"] });

    fireEvent.click(screen.getByRole("button", { name: "Resumir el expediente" }));
    expect(resumir).toHaveBeenCalledWith({ idExterno: "EXP-1", titulo: EXPEDIENTE.titulo, model: undefined });
  });

  it("con los marcados del Investigador pregunta sobre ellos, con sus ajustes", () => {
    const opciones = { model: "m", topK: 10, extras: { ccaa: ["Madrid"] } };
    const expedientes = [EXPEDIENTE, { id: "EXP-2", titulo: "Otro" }];
    abrir({ contexto: { expedientes, origen: "investigador" }, opciones });
    render(<AsistentePanel />);

    escribir("Pregunta sobre los 2 expedientes…", "¿Cuál exige más?");
    enviar();
    expect(send).toHaveBeenCalledWith("¿Cuál exige más?", { ...opciones, idsExternos: ["EXP-1", "EXP-2"] });
  });

  it("con el ámbito del Investigador aplicado no dice que responde sobre todas", () => {
    abrir({ contexto: { expedientes: [], origen: "investigador" }, opciones: { extras: { ccaa: ["Madrid"] } } });
    render(<AsistentePanel />);
    expect(screen.getByText("las licitaciones de tu ámbito")).toBeInTheDocument();
    expect(screen.queryByText("todas las licitaciones")).toBeNull();
  });

  it("quitar un expediente del alcance lo saca de la siguiente pregunta", () => {
    abrirFicha();
    render(<AsistentePanel />);
    fireEvent.click(screen.getByRole("button", QUITAR));
    expect(screen.getByText("todas las licitaciones")).toBeInTheDocument();
  });

  it("atiende la pregunta con la que se abrió, una sola vez", () => {
    render(<AsistentePanel />);
    abrir({ pregunta: "pregunta semilla" });
    expect(send.mock.calls).toEqual([["pregunta semilla", { idsExternos: [] }]]);
    expect(useAsistente.getState().pedido).toBeNull();
  });

  it("en modo estricto (efectos dobles al montar) la pregunta sale una sola vez", () => {
    abrir({ pregunta: "solo una vez" });
    render(<AsistentePanel />, { wrapper: React.StrictMode });
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("una pregunta «nueva» empieza conversación antes de preguntar", () => {
    render(<AsistentePanel />);
    abrir({ pregunta: "otra investigación", nueva: true });
    expect(reset).toHaveBeenCalledOnce();
    expect(send).toHaveBeenCalledWith("otra investigación", { idsExternos: [] });
  });

  it("mientras responde enseña Detener en lugar de Enviar y un esqueleto, sin ejemplos", () => {
    conTurno({}, { loading: true });
    const { container } = render(<AsistentePanel />);

    expect(screen.queryByText("Preguntas de ejemplo")).not.toBeInTheDocument();
    expect(container.querySelector(".tf-shimmer")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Enviar/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Detener/i }));
    expect(stop).toHaveBeenCalledOnce();
  });

  it("dice el fallo con el mensaje humano", async () => {
    chatState = { ...chatInicial, error: new ApiError(503, "Servicio temporalmente no disponible.") };
    render(<AsistentePanel />);
    expect(await screen.findByRole("alert", {}, ESPERA_HILO)).toHaveTextContent(
      "Error del servidor. Vuelve a intentarlo en unos segundos.",
    );
  });

  it("pinta los turnos y enlaza los id_externo de la respuesta a su ficha", async () => {
    conTurno({
      content: "La licitación placsp:L01:2025/031 se adjudicó el 2026-05-14.",
      askMeta: { contexto: "general", ids_contexto: ["placsp:L01:2025/031"] },
    });
    render(<AsistentePanel />);

    // Un solo enlace: la fecha no es un expediente.
    const link = await screen.findByRole("link", {}, ESPERA_HILO);
    expect(link).toHaveAccessibleName("placsp:L01:2025/031");
    expect(link).toHaveAttribute("href", "/detalle?lic=placsp%3AL01%3A2025%2F031");
    expect(screen.getByText("la pregunta")).toBeInTheDocument();
    expect(screen.getByText(/se adjudicó el 2026-05-14/)).toBeInTheDocument();
  });

  it("enseña el cursor mientras se emite", async () => {
    conTurno({ content: "Respondiendo" }, { streaming: true });
    render(<AsistentePanel />);
    expect(await screen.findByText("▌", {}, ESPERA_HILO)).toBeInTheDocument();
  });

  it("enseña las fuentes del pliego de un turno", async () => {
    const chunks = [{ chunk_index: 0, texto: "fragmento del pliego", tipo: "legal", filename: "PCAP.pdf" }];
    conTurno({
      content: "La solvencia exigida es ISO 9001.",
      fuentes: [{ id_externo: "EXP-1", titulo: "Implantación", chunks }],
    });
    render(<AsistentePanel />);

    fireEvent.click(await screen.findByRole("button", { name: /Fuentes del pliego \(1\)/i }, ESPERA_HILO));
    expect(screen.getByText(/fragmento del pliego/)).toBeInTheDocument();
    expect(screen.getByText(/PCAP\.pdf/)).toBeInTheDocument();
  });

  it("avisa del modo degradado con las licitaciones encontradas", async () => {
    conTurno({ degraded: { reason: "provider_error", docs: [{ id_externo: "LIC-1", titulo: "Licitación uno" }] } });
    render(<AsistentePanel />);

    expect(await screen.findByRole("status", {}, ESPERA_HILO)).toHaveTextContent("El asistente no está disponible");
    expect(screen.getByRole("link", { name: "Licitación uno" })).toHaveAttribute("href", "/detalle?lic=LIC-1");
  });

  it("«Regenerar» de un resumen rehace ese turno", async () => {
    abrirFicha();
    conTurno({ content: "Objeto: soporte.", modo: "resumen", expedientesPedidos: ["EXP-1"] });
    render(<AsistentePanel />);

    fireEvent.click(await screen.findByRole("button", { name: "Regenerar" }, ESPERA_HILO));
    expect(regenerarResumen).toHaveBeenCalledWith(1, { model: undefined });
  });

  it("«Nueva conversación» la borra", () => {
    conTurno({ content: "r" });
    render(<AsistentePanel />);
    fireEvent.click(screen.getByRole("button", { name: /Nueva conversación/i }));
    expect(reset).toHaveBeenCalledOnce();
  });

  it("una pregunta de ejemplo es un botón y se envía al pulsarla", () => {
    render(<AsistentePanel />);
    const boton = screen.getByRole("button", { name: EJEMPLO });
    expect(boton).toHaveAttribute("type", "button");
    fireEvent.click(boton);
    expect(send).toHaveBeenCalledWith(EJEMPLO, { idsExternos: [] });
  });
});

describe("BarraAsistente", () => {
  it("abre el asistente con la pregunta, sobre todas las licitaciones", () => {
    abrirFicha();
    render(<BarraAsistente />);
    const input = escribir("Pregúntale a tus licitaciones…", "¿Cuántas licitaciones hay?");
    fireEvent.submit(input.closest("form")!);

    const estado = useAsistente.getState();
    expect(estado.abierto).toBe(true);
    expect(estado.contexto.expedientes).toEqual([]);
    expect(estado.pedido).toMatchObject({ texto: "¿Cuántas licitaciones hay?" });
  });

  it("vacía no abre nada", () => {
    render(<BarraAsistente />);
    fireEvent.submit(screen.getByRole("button", { name: /Preguntar/i }).closest("form")!);
    expect(useAsistente.getState().abierto).toBe(false);
  });

  it("es un campo más de la consola: superficie opaca, sin halo, sombra ni destello", () => {
    const { container } = render(<BarraAsistente className="mi-clase" />);
    const form = container.querySelector("form")!;
    expect(form).toHaveClass("bg-card", "mi-clase");
    expect(container.innerHTML).not.toMatch(/gradient|blur-|tf-card-shadow|shadow-|bg-card\/|lucide-sparkles/);
    // El glifo de la IA es decorativo y va en gris: el acento es «Preguntar».
    const glifo = form.querySelector("svg")!;
    expect(glifo).toHaveAttribute("aria-hidden", "true");
    expect(glifo).toHaveClass("text-muted-foreground");
  });
});
