import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import type { ActiveLearning } from "../../../_hooks/use-active-learning";
import type { SenalClasificador, Strategy } from "../../../_lib/active-learning";
import { LabelingQueue } from "../labeling-queue";

const NO_VALIDADA: SenalClasificador = { validada: false, motivo: "sin_version_activa", version: null };
const VALIDADA: SenalClasificador = { validada: true, motivo: null, version: 3 };

// D55: sin versión validada del clasificador SAP la cola no enseña su confianza, y lo explica.
it.each<[string, Strategy, SenalClasificador, number]>([
  ["avisa si el clasificador no está validado", "desacuerdo", NO_VALIDADA, 1],
  ["no avisa en la cola aleatoria, que no usa el clasificador SAP", "random", NO_VALIDADA, 0],
  ["no avisa con una versión validada", "uncertainty", VALIDADA, 0],
])("LabelingQueue: %s", (_caso, strategy, senalClasificador, avisos) => {
  // Solo lo que la cola vacía lee; el resto del hook no participa.
  const estado = {
    items: [],
    pendingItems: [],
    queueLoading: false,
    queueError: null,
    retryQueue: vi.fn(),
    dismissedCount: 0,
    strategy,
    setStrategy: vi.fn(),
    senalClasificador,
  } as unknown as ActiveLearning;
  render(<LabelingQueue estado={estado} />);

  expect(screen.queryAllByText(/La confianza del clasificador SAP no se muestra/)).toHaveLength(avisos);
});
