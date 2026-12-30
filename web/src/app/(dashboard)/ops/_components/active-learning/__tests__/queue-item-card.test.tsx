/**
 * La tarjeta de la cola por desacuerdo: por qué está el expediente en la cola,
 * qué propone el LLM, el atajo para aceptarlo de un clic y el formulario de
 * familias y fabricantes, que no depende de que haya modelo.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import type { EtiquetaTaxonomia, LlmProposal, QueueItem } from "../../../_lib/active-learning";
import { QueueItemCard } from "../queue-item-card";

type Props = ComponentProps<typeof QueueItemCard>;

const ITEM: QueueItem = {
  ...respuestaDeContrato("/api/v1/feedback/queue").items[0],
  id_externo: "EXP-1",
  titulo: "Mantenimiento de la sede electrónica",
  motivo: "familias_distintas",
  llm: { es_ti: true, confianza_es_ti: 0.9, familias: ["DESARROLLO"], sin_evidencia: false },
};

const TAXONOMIA: EtiquetaTaxonomia[] = [
  { codigo: "SAP", etiqueta: "SAP", tipo: "fabricante" },
  { codigo: "ORACLE", etiqueta: "Oracle", tipo: "fabricante" },
  { codigo: "CLOUD_INFRA", etiqueta: "Infraestructura, cloud y redes", tipo: "categoria" },
  { codigo: "DESARROLLO", etiqueta: "Desarrollo de software", tipo: "categoria" },
  { codigo: "RRHH_NOMINA", etiqueta: "RRHH y nómina", tipo: "categoria" },
];

function pintar(item: Partial<QueueItem> = {}, seleccion: string[] = []): Props {
  const props: Props = {
    item: { ...ITEM, ...item },
    activeModel: null,
    taxonomia: TAXONOMIA,
    seleccion,
    note: "",
    noteExpanded: false,
    descExpanded: false,
    isSubmitting: false,
    onSelectTech: vi.fn(),
    onToggleTech: vi.fn(),
    onClearSelection: vi.fn(),
    onToggleNote: vi.fn(),
    onToggleDesc: vi.fn(),
    onNoteChange: vi.fn(),
    onConfirm: vi.fn(),
    onNotRelevant: vi.fn(),
    onSkip: vi.fn(),
    onAcceptLlm: vi.fn(),
    onTiWithoutFamily: vi.fn(),
  };
  render(<QueueItemCard {...props} />, { wrapper: conProveedores() });
  return props;
}

const aceptar = () => screen.queryByRole("button", { name: "Aceptar propuesta" });

describe("QueueItemCard — cola por desacuerdo", () => {
  it.each([
    ["familias_distintas", "El LLM y las reglas ven familias distintas"],
    ["legado", /Etiqueta heredada/],
    // Un motivo que no conoce se enseña tal cual.
    ["motivo_nuevo", "motivo_nuevo"],
  ])("dice por qué está en la cola: %s", (motivo, texto) => {
    pintar({ motivo });

    expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it.each([
    ["Aceptar propuesta", "onAcceptLlm"],
    ["No es TI", "onNotRelevant"],
    ["Es TI, sin familia", "onTiWithoutFamily"],
    ["Es TI: Desarrollo de software", "onConfirm"],
  ] as const)("«%s» llama a %s", (name, manejador) => {
    const props = pintar({}, ["DESARROLLO", "SAP"]);

    fireEvent.click(screen.getByRole("button", { name }));

    expect(props[manejador]).toHaveBeenCalledTimes(1);
  });

  it("enseña la propuesta del LLM con su confianza", () => {
    pintar();

    expect(screen.getByText("Propuesta del LLM: es TI · DESARROLLO")).toBeInTheDocument();
    expect(screen.getByText(/90%/)).toBeInTheDocument();
  });

  it("si el LLM dijo que no es TI, la propuesta lo dice", () => {
    pintar({ llm: { es_ti: false, confianza_es_ti: 0.7, familias: [], sin_evidencia: false } });

    expect(screen.getByText("Propuesta del LLM: no es TI")).toBeInTheDocument();
  });

  it("sin propuesta del LLM no pinta «Aceptar propuesta»", () => {
    pintar({ llm: null });

    expect(aceptar()).toBeNull();
    expect(screen.queryByText(/Propuesta del LLM/)).toBeNull();
  });

  it.each<[string, LlmProposal, (string | RegExp)[]]>([
    [
      // Las respuestas anteriores al prompt v3 no traen `relevante` que enviar.
      "no dijo si es TI",
      { es_ti: null, confianza_es_ti: null, familias: ["SAP"], sin_evidencia: false },
      ["Familias del LLM: SAP"],
    ],
    [
      "no sostuvo sus citas",
      { es_ti: true, confianza_es_ti: 0.9, familias: [], sin_evidencia: true },
      ["Propuesta del LLM: es TI", /sin una cita del anuncio/],
    ],
  ])("si el LLM %s, lo enseña y no ofrece aceptar", (_caso, llm, textos) => {
    pintar({ llm });

    for (const texto of textos) expect(screen.getByText(texto)).toBeInTheDocument();
    expect(aceptar()).toBeNull();
  });

  // `confidence` es un 0,5 de relleno (el contrato lo exige `float`);
  // `sin_confianza` dice que no es un dato.
  const SIN_PROBA = { confidence: 0.5, uncertainty: 0, sin_confianza: true };

  it("sin ml_proba no enseña una confianza inventada", () => {
    pintar(SIN_PROBA);

    expect(screen.queryByText(/Confianza en que es TI/)).toBeNull();
    expect(screen.getByText("Sin predicción del modelo para esta licitación.")).toBeInTheDocument();
  });

  it("no niega la predicción de un expediente que está en la cola por ella", () => {
    pintar({ ...SIN_PROBA, motivo: "modelo_dudoso" });

    expect(screen.getByText("El clasificador le dio una puntuación intermedia")).toBeInTheDocument();
    expect(screen.queryByText(/Sin predicción del modelo/)).toBeNull();
  });

  it("con ml_proba enseña la confianza del modelo", () => {
    pintar({ confidence: 0.97, uncertainty: 0.47, sin_confianza: false });

    expect(screen.getByText(/Confianza en que es TI/)).toBeInTheDocument();
  });
});

describe("QueueItemCard — familias y fabricantes", () => {
  it.each([
    ["Familias", ["Infraestructura, cloud y redes", "Desarrollo de software", "RRHH y nómina"]],
    ["Fabricantes", ["SAP", "Oracle"]],
  ])("ofrece la taxonomía entera aunque no haya modelo: %s", (name, etiquetas) => {
    pintar({ model: null });

    const botones = within(screen.getByRole("group", { name })).getAllByRole("button");
    expect(botones.map((b) => b.textContent)).toEqual(etiquetas);
  });

  it("marcar una etiqueta llama a onToggleTech con su código", () => {
    const props = pintar();

    fireEvent.click(screen.getByRole("button", { name: "RRHH y nómina" }));

    expect(props.onToggleTech).toHaveBeenCalledWith("RRHH_NOMINA");
  });

  it("la selección se ve marcada, y la primera es la principal", () => {
    pintar({}, ["DESARROLLO", "SAP"]);

    const pulsado = (name: string) => screen.getByRole("button", { name }).getAttribute("aria-pressed");
    expect(pulsado("Desarrollo de software (principal)")).toBe("true");
    expect(pulsado("SAP")).toBe("true");
    expect(pulsado("Oracle")).toBe("false");
  });

  it("sin selección, «Es TI» pide elegir y no se puede pulsar", () => {
    pintar();

    expect(screen.getByRole("button", { name: "Es TI: elige familia" })).toBeDisabled();
  });
});
