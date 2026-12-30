import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import type { ActiveLearning } from "../../../_hooks/use-active-learning";
import type { SenalClasificador, Strategy } from "../../../_lib/active-learning";
import { LabelingQueue } from "../labeling-queue";

const NO_VALIDADA: SenalClasificador = { validada: false, motivo: "sin_version_activa", version: null };
const VALIDADA: SenalClasificador = { validada: true, motivo: null, version: 3 };

/** Solo lo que la cola vacía lee; el resto del hook no participa. */
const colaVacia = (strategy: Strategy, senalClasificador: SenalClasificador | null) => ({
  items: [],
  pendingItems: [],
  queueLoading: false,
  queueError: null,
  retryQueue: vi.fn(),
  dismissedCount: 0,
  strategy,
  setStrategy: vi.fn(),
  senalClasificador,
});

// D55: sin versión validada del clasificador la cola no enseña su confianza, y lo explica.
it.each<[string, Strategy, SenalClasificador, number, number]>([
  ["avisa si el clasificador no está validado", "desacuerdo", NO_VALIDADA, 1, 0],
  ["dice que «Incertidumbre» es entonces una muestra aleatoria", "uncertainty", NO_VALIDADA, 1, 1],
  ["no avisa en la cola aleatoria, que no usa el clasificador", "random", NO_VALIDADA, 0, 0],
  ["no avisa con una versión validada", "uncertainty", VALIDADA, 0, 0],
])("LabelingQueue: %s", (_caso, strategy, senalClasificador, avisos, alAzar) => {
  render(<LabelingQueue estado={colaVacia(strategy, senalClasificador) as unknown as ActiveLearning} />);

  expect(screen.queryAllByText(/La confianza del clasificador de informática no se muestra/)).toHaveLength(avisos);
  expect(screen.queryAllByText(/«Incertidumbre» trae una muestra aleatoria/)).toHaveLength(alAzar);
});

/** La cola con tres expedientes; `revisados` son los que la persona ya decidió. */
function ColaDePrueba() {
  const [revisados, setRevisados] = useState<string[]>([]);
  const items = ["Primera", "Segunda", "Tercera"].map((titulo, i) => ({
    ...respuestaDeContrato("/api/v1/feedback/queue").items[0],
    id_externo: `EXP-${i + 1}`,
    titulo,
    url_origen: null,
    motivo: "familias_distintas",
  }));
  const estado = {
    ...colaVacia("desacuerdo", null),
    items,
    pendingItems: items.filter((it) => !revisados.includes(it.id_externo)),
    dismissedCount: revisados.length,
    activeModel: null,
    taxonomia: [],
    notes: {},
    expandedNotes: new Set(),
    expandedDesc: new Set(),
    seleccionDe: () => [],
    skip: (id: string) => setRevisados((previos) => [...previos, id]),
  };
  return <LabelingQueue estado={estado as unknown as ActiveLearning} />;
}

describe("LabelingQueue: una ficha abierta", () => {
  const montar = () => render(<ColaDePrueba />, { wrapper: conProveedores() });
  const abierta = (titulo: string) => screen.getByRole("group", { name: `Etiquetar: ${titulo}` });

  it("abre la primera y deja las demás en una línea que la abre al pulsarla", () => {
    montar();
    expect(abierta("Primera")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Saltar" })).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: /Tercera/ }));

    expect(abierta("Tercera")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Primera/ })).toHaveAttribute("aria-expanded", "false");
  });

  it("al decidir una abre la siguiente, con el foco, y no vuelve a la primera", () => {
    montar();
    const segunda = screen.getByRole("button", { name: /Segunda/ });
    segunda.focus();
    fireEvent.click(segunda);

    const saltar = screen.getByRole("button", { name: "Saltar" });
    saltar.focus();
    fireEvent.click(saltar);

    expect(abierta("Tercera")).toHaveFocus();
    expect(screen.getByText("1 de 3 revisadas en esta sesión")).toBeInTheDocument();
  });

  it("tras la última vuelve a las que quedaron atrás", () => {
    montar();
    fireEvent.click(screen.getByRole("button", { name: /Tercera/ }));
    fireEvent.click(screen.getByRole("button", { name: "Saltar" }));
    expect(abierta("Primera")).toBeInTheDocument();
  });
});
