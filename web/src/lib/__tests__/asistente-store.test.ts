/** El asistente único: si está abierto, sobre qué responde y qué se le ha pedido al abrirlo. */
import { beforeEach, describe, expect, it } from "vitest";
import { useAsistente } from "@/lib/asistente-store";
import { useUiStore } from "@/lib/ui-store";

const [A, B, C, D] = ["A", "B", "C", "D"].map((id) => ({ id, titulo: `Expediente ${id}` }));

/** El estado de ahora, con sus acciones. */
const asistente = () => useAsistente.getState();

beforeEach(() => {
  asistente().reiniciar();
  useUiStore.setState({ commandOpen: false });
});

describe("asistente — abrir con contexto", () => {
  it("empieza cerrado, sobre todas las licitaciones y sin nada pedido", () => {
    expect(asistente()).toMatchObject({ abierto: false, contexto: { expedientes: [], origen: null }, pedido: null });
  });

  it("la ficha lo abre con su expediente, y abrirlo cierra la paleta de comandos", () => {
    useUiStore.setState({ commandOpen: true });
    asistente().abrir({ contexto: { expedientes: [A], origen: "ficha" } });
    expect(asistente()).toMatchObject({ abierto: true, contexto: { expedientes: [A], origen: "ficha" } });
    expect(useUiStore.getState().commandOpen).toBe(false);
  });

  it("abrir sin contexto conserva el que había: es volver a la conversación", () => {
    asistente().abrir({ contexto: { expedientes: [A], origen: "oportunidad" } });
    asistente().setAbierto(false);
    asistente().abrir();
    expect(asistente().contexto.expedientes).toEqual([A]);
  });

  it("un contexto nuevo sustituye las opciones del anterior", () => {
    asistente().abrir({ contexto: { expedientes: [], origen: "investigador" }, opciones: { topK: 20 } });
    asistente().abrir({ contexto: { expedientes: [A], origen: "ficha" } });
    expect(asistente().opciones).toEqual({});
  });

  it("nunca pasa de tres expedientes: es el tope de `POST /ask`", () => {
    asistente().abrir({ contexto: { expedientes: [A, B, C, D], origen: "comparacion" } });
    expect(asistente().contexto.expedientes).toEqual([A, B, C]);
  });

  it("una pregunta al abrir queda pedida, con una clave nueva cada vez", () => {
    asistente().abrir({ pregunta: "¿Qué vence?" });
    const primero = asistente().pedido;
    asistente().abrir({ pregunta: "¿Qué vence?" });
    expect(primero).toMatchObject({ texto: "¿Qué vence?", nueva: false });
    expect(asistente().pedido?.clave).toBeGreaterThan(primero!.clave);
  });

  it("atender un pedido lo retira, salvo que ya haya otro más nuevo", () => {
    asistente().abrir({ pregunta: "uno" });
    const { clave } = asistente().pedido!;
    asistente().abrir({ pregunta: "dos" });
    asistente().atender(clave);
    expect(asistente().pedido).toMatchObject({ texto: "dos" });
    asistente().atender(asistente().pedido!.clave);
    expect(asistente().pedido).toBeNull();
  });
});

describe("asistente — la selección del Investigador", () => {
  it("marcar un resultado empieza una selección propia, aunque hubiera otro contexto", () => {
    asistente().abrir({ contexto: { expedientes: [A], origen: "ficha" } });
    asistente().alternarExpediente(B, "investigador");
    expect(asistente().contexto).toEqual({ expedientes: [B], origen: "investigador" });
  });

  it("marca y desmarca dentro de la selección, hasta tres", () => {
    for (const expediente of [A, B, C]) asistente().alternarExpediente(expediente, "investigador");
    expect(asistente().alternarExpediente(D, "investigador")).toBe(false);
    expect(asistente().contexto.expedientes).toEqual([A, B, C]);
    asistente().alternarExpediente(B, "investigador");
    expect(asistente().contexto.expedientes).toEqual([A, C]);
  });

  it("los ajustes de una pantalla solo se fijan si el contexto es suyo", () => {
    asistente().abrir({ contexto: { expedientes: [A], origen: "ficha" } });
    asistente().fijarOpciones("investigador", { topK: 20 });
    expect(asistente().opciones).toEqual({});
    asistente().alternarExpediente(B, "investigador");
    asistente().fijarOpciones("investigador", { topK: 20 });
    expect(asistente().opciones).toEqual({ topK: 20 });
  });

  it("quitar un expediente lo saca del contexto, y soltar los de un origen deja todas las licitaciones", () => {
    asistente().abrir({ contexto: { expedientes: [A, B], origen: "investigador" } });
    asistente().quitarExpediente("A");
    expect(asistente().contexto.expedientes).toEqual([B]);
    asistente().soltarExpedientes("ficha");
    expect(asistente().contexto.expedientes).toEqual([B]);
    asistente().soltarExpedientes("investigador");
    expect(asistente().contexto).toEqual({ expedientes: [], origen: null });
  });
});
