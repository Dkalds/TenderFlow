/**
 * D55: sin versión activa del clasificador que haya pasado el gate, la cola
 * no enseña su confianza (la API manda `sin_confianza`) y explica por qué.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { TooltipProvider } from "@/components/ui/tooltip";
import { respuestaDeContrato } from "@/test/contrato";
import type { ActiveLearning } from "../../../_hooks/use-active-learning";
import type { SenalClasificador, Strategy } from "../../../_lib/active-learning";
import { LabelingQueue } from "../labeling-queue";

const AVISO = /La confianza del clasificador de informática no se muestra/;

function estado(strategy: Strategy, senalClasificador: SenalClasificador | null): ActiveLearning {
  // Solo lo que la cola vacía lee; el resto del hook no participa.
  return {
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
}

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
  return (
    <TooltipProvider>
      <LabelingQueue
        estado={
          {
            ...estado("desacuerdo", null),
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
          } as unknown as ActiveLearning
        }
      />
    </TooltipProvider>
  );
}

describe("LabelingQueue — una ficha abierta", () => {
  it("abre la primera y deja las demás en una línea que la abre al pulsarla", () => {
    render(<ColaDePrueba />);
    expect(screen.getByRole("group", { name: "Etiquetar: Primera" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Saltar" })).toHaveLength(1);

    fireEvent.click(screen.getByRole("button", { name: /Tercera/ }));

    expect(screen.getByRole("group", { name: "Etiquetar: Tercera" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Primera/ })).toHaveAttribute("aria-expanded", "false");
  });

  it("al decidir una abre la siguiente, con el foco, y no vuelve a la primera", () => {
    render(<ColaDePrueba />);
    const segunda = screen.getByRole("button", { name: /Segunda/ });
    segunda.focus();
    fireEvent.click(segunda);

    const saltar = screen.getByRole("button", { name: "Saltar" });
    saltar.focus();
    fireEvent.click(saltar);

    expect(screen.getByRole("group", { name: "Etiquetar: Tercera" })).toHaveFocus();
    expect(screen.getByText("1 de 3 revisadas en esta sesión")).toBeInTheDocument();
  });

  it("tras la última vuelve a las que quedaron atrás", () => {
    render(<ColaDePrueba />);
    fireEvent.click(screen.getByRole("button", { name: /Tercera/ }));
    fireEvent.click(screen.getByRole("button", { name: "Saltar" }));
    expect(screen.getByRole("group", { name: "Etiquetar: Primera" })).toBeInTheDocument();
  });
});

const NO_VALIDADA: SenalClasificador = { validada: false, motivo: "sin_version_activa", version: null };

describe("LabelingQueue — señal del clasificador (D55)", () => {
  it("avisa de que la confianza no se muestra si el clasificador no está validado", () => {
    render(<LabelingQueue estado={estado("desacuerdo", NO_VALIDADA)} />);
    expect(screen.getByText(AVISO)).toBeInTheDocument();
    expect(screen.queryByText(/muestra aleatoria/)).not.toBeInTheDocument();
  });

  it("dice que sin versión validada «Incertidumbre» es una muestra aleatoria", () => {
    render(<LabelingQueue estado={estado("uncertainty", NO_VALIDADA)} />);
    expect(screen.getByText(/«Incertidumbre» trae una muestra aleatoria/)).toBeInTheDocument();
  });

  it("no avisa en la cola aleatoria, que no usa el clasificador", () => {
    render(<LabelingQueue estado={estado("random", NO_VALIDADA)} />);
    expect(screen.queryByText(AVISO)).not.toBeInTheDocument();
  });

  it("no avisa con una versión validada", () => {
    render(<LabelingQueue estado={estado("uncertainty", { validada: true, motivo: null, version: 3 })} />);
    expect(screen.queryByText(AVISO)).not.toBeInTheDocument();
  });
});
