import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { PesosScoringCard } from "../_components/pesos-scoring-card";
import { sumWeights } from "../_lib/pesos";
import { repartirPesos } from "../_lib/reparto-pesos";

/** Los deslizadores se mueven con el teclado: jsdom no tiene geometría para un arrastre. */

const PESOS = {
  importe: 20,
  plazo: 15,
  competencia: 20,
  margen: 20,
  afinidad: 15,
  senal_tecnica: 10,
  organo_anula_frecuente: 8,
};

function renderCard() {
  const props = { weights: PESOS, onWeightsChange: vi.fn(), onWeightChange: vi.fn(), onReset: vi.fn() };
  return { ...render(<PesosScoringCard {...props} />), props };
}

// Por etiqueta y no por rol: el nombre accesible de todo el árbol, consulta
// a consulta, se llevaba segundos. El rol lo fija el primer caso.
const deslizador = (nombre: string) => screen.getByLabelText(`Peso de ${nombre}`);
const botonFijar = (nombre: string) => screen.getByLabelText(`Fijar el peso de ${nombre}`);
const pulsar = (elemento: HTMLElement, key: string, veces = 1) => {
  for (let i = 0; i < veces; i += 1) fireEvent.keyDown(elemento, { key });
};

describe("PesosScoringCard", () => {
  it("la penalización no es una dimensión: es un interruptor, sin deslizador ni sitio en el 100", () => {
    const { rerender, props } = renderCard();
    expect(screen.getAllByRole("slider")).toHaveLength(6);
    expect(
      screen.getByRole("img", { name: /Reparto de los 100 puntos: Importe 20, Plazo 15, Competencia 20/ }),
    ).toBeInTheDocument();
    const interruptor = screen.getByRole("switch", { name: /Penalizar órganos que anulan/ });
    expect(interruptor).toBeChecked();

    fireEvent.click(interruptor);
    expect(props.onWeightChange).toHaveBeenCalledWith("organo_anula_frecuente", 0);

    // Encenderla le devuelve su peso.
    rerender(<PesosScoringCard {...props} weights={{ ...PESOS, organo_anula_frecuente: 0 }} />);
    fireEvent.click(interruptor);
    expect(props.onWeightChange).toHaveBeenLastCalledWith("organo_anula_frecuente", 8);
  });

  it("subir un peso baja los demás y la suma sigue en 100", () => {
    const { props } = renderCard();
    pulsar(deslizador("Importe"), "ArrowRight");

    expect(props.onWeightsChange).toHaveBeenCalledTimes(1);
    const siguientes = props.onWeightsChange.mock.calls[0][0];
    // La penalización no es parte del reparto: viaja como estaba.
    expect(siguientes).toMatchObject({ importe: 21, organo_anula_frecuente: 8 });
    expect(sumWeights(siguientes)).toBe(100);
  });

  it("una tanda de flechas reparte como un solo movimiento, sin igualar a las demás", () => {
    // La tarjeta con estado, como en la página: cada paso vuelve como `weights`.
    let vigentes: Record<string, number> = PESOS;
    function ConEstado() {
      const [pesos, setPesos] = useState<Record<string, number>>(PESOS);
      // eslint-disable-next-line react-hooks/globals -- el test lee el estado desde fuera
      vigentes = pesos;
      return <PesosScoringCard weights={pesos} onWeightsChange={setPesos} onWeightChange={vi.fn()} onReset={vi.fn()} />;
    }
    render(<ConEstado />);

    // Cinco pasos bastan para separar las dos formas de repartir: encadenando
    // paso a paso, el punto de cada flecha sale siempre de la dimensión mayor
    // y a los cinco ya da 15/18/17/15/10 en vez de 14/19/19/14/9.
    pulsar(deslizador("Importe"), "ArrowRight", 5);
    expect(vigentes).toEqual(repartirPesos(PESOS, "importe", 25));
    expect(vigentes).toMatchObject({ importe: 25, plazo: 14, competencia: 19, margen: 19, senal_tecnica: 9 });

    // Y deshacer el camino devuelve cada peso a su sitio.
    pulsar(deslizador("Importe"), "ArrowLeft", 5);
    expect(vigentes).toEqual(PESOS);
  });

  it("un peso fijado no se mueve cuando cambia otro, y restablecer lo suelta", () => {
    const { props } = renderCard();

    fireEvent.click(botonFijar("Plazo"));
    expect(screen.getByRole("button", { name: "Soltar el peso de Plazo" })).toHaveAttribute("aria-pressed", "true");
    expect(deslizador("Plazo")).toHaveAttribute("data-disabled");

    pulsar(deslizador("Importe"), "End");
    const siguientes = props.onWeightsChange.mock.calls[0][0];
    // «Fin» pide 100; lo más que puede tomar es lo que no está fijado.
    expect(siguientes).toMatchObject({ plazo: 15, importe: 85 });
    expect(sumWeights(siguientes)).toBe(100);

    fireEvent.click(screen.getByText("Restablecer"));
    expect(props.onReset).toHaveBeenCalledTimes(1);
    expect(botonFijar("Plazo")).toHaveAttribute("aria-pressed", "false");
  });

  it("con todos los demás fijados no queda con qué compensar y lo dice", () => {
    renderCard();

    for (const nombre of ["Plazo", "Competencia", "Margen esperado", "Afinidad (palabras clave)", "Señal técnica"]) {
      fireEvent.click(botonFijar(nombre));
    }

    expect(deslizador("Importe")).toHaveAttribute("data-disabled");
    expect(screen.getByText(/no queda con qué compensar/)).toBeInTheDocument();
  });
});
