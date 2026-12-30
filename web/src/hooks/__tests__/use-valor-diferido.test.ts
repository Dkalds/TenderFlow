/** El campo con espera que separa la búsqueda del ámbito de la URL. */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useValorDiferido } from "@/hooks/use-valor-diferido";

const RETRASO = 300;

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

function montarCampo(externo = "") {
  const aplicar = vi.fn<(valor: string) => void>();
  const { result, rerender } = renderHook((props) => useValorDiferido(props.externo, props.aplicar, RETRASO), {
    initialProps: { externo, aplicar },
  });
  return {
    aplicar,
    rerender,
    valor: () => result.current.valor,
    teclear: (valor: string) => act(() => result.current.cambiar(valor)),
    enter: (valor: string) => act(() => result.current.aplicarYa(valor)),
    esperar: (ms: number) => act(() => vi.advanceTimersByTime(ms)),
  };
}

describe("useValorDiferido", () => {
  it("enseña lo tecleado en el acto y lo aplica una sola vez, 300 ms después de la última tecla", () => {
    const { aplicar, valor, teclear, esperar } = montarCampo();

    teclear("s");
    esperar(200);
    teclear("sa");
    esperar(200);
    teclear("sap");
    expect(valor()).toBe("sap");
    esperar(RETRASO - 1);
    expect(aplicar).not.toHaveBeenCalled();

    esperar(1);
    expect(aplicar.mock.calls).toEqual([["sap"]]);
  });

  it("Enter aplica en el acto y no deja una segunda aplicación pendiente", () => {
    const { aplicar, teclear, enter, esperar } = montarCampo();

    teclear("obras");
    enter("obras");
    expect(aplicar.mock.calls).toEqual([["obras"]]);

    esperar(RETRASO * 2);
    expect(aplicar).toHaveBeenCalledTimes(1);
  });

  it("no aplica nada si lo tecleado vuelve a ser lo que ya había fuera", () => {
    const { aplicar, teclear, esperar } = montarCampo("sap");

    teclear("sapo");
    teclear("sap");
    esperar(RETRASO);

    expect(aplicar).not.toHaveBeenCalled();
  });

  it("un cambio externo (limpiar, deshacer, un enlace) manda y descarta lo pendiente", () => {
    const { aplicar, valor, rerender, teclear, esperar } = montarCampo("obras");

    teclear("obras de");
    rerender({ externo: "", aplicar });
    expect(valor()).toBe("");

    esperar(RETRASO * 2);
    expect(aplicar).not.toHaveBeenCalled();
  });

  it("el eco de un valor propio no pisa la tecla que llegó después", () => {
    const { aplicar, valor, rerender, teclear, esperar } = montarCampo();

    teclear("sa");
    esperar(RETRASO);
    // La «p» llega antes de que la URL devuelva «sa».
    teclear("sap");
    rerender({ externo: "sa", aplicar });
    expect(valor()).toBe("sap");

    esperar(RETRASO);
    expect(aplicar.mock.calls).toEqual([["sa"], ["sap"]]);
  });

  it("cambiar la función de aplicar entre renders no reinicia la espera", () => {
    const { aplicar, rerender, teclear, esperar } = montarCampo();
    const segunda = vi.fn();

    teclear("sap");
    esperar(200);
    rerender({ externo: "", aplicar: segunda });
    esperar(100);

    expect(aplicar).not.toHaveBeenCalled();
    expect(segunda).toHaveBeenCalledWith("sap");
  });
});
