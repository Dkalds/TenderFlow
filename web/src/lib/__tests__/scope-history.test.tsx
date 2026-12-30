/**
 * Historial del ámbito (`lib/scope-history.ts`): la pila pura y el hook
 * observador. El historial se alimenta mirando el ámbito, no los botones, así
 * que también entra en la pila un cross-filter o una vista guardada.
 */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { useValorDiferido } from "@/hooks/use-valor-diferido";
import { EMPTY_SCOPE, scopeKey, useFilters, type ScopeSnapshot } from "@/lib/filters";
import { useScopeHistory, useScopeHistoryStore } from "@/lib/scope-history";

const busqueda = (q: string): ScopeSnapshot => ({ ...EMPTY_SCOPE, q });
const historial = () => useScopeHistoryStore.getState();

beforeEach(() => useScopeHistoryStore.setState({ past: [], future: [], pendingKey: null, lastKey: null }));

describe("useScopeHistoryStore", () => {
  it("record apila el ámbito anterior, anota el nuevo y descarta el futuro", () => {
    // Rehacer tras una rama nueva mentiría.
    useScopeHistoryStore.setState({ future: [busqueda("descartado")] });
    historial().record(busqueda("obras"), "q=grúas");
    expect(historial()).toMatchObject({ past: [busqueda("obras")], future: [], lastKey: "q=grúas" });
  });

  it("record recorta la pila a 40 entradas y tira las más antiguas", () => {
    for (let i = 0; i < 45; i += 1) historial().record(busqueda(`paso-${i}`), `q=paso-${i + 1}`);
    const { past } = historial();
    expect(past).toHaveLength(40);
    expect(past[0].q).toBe("paso-5");
    expect(past[39].q).toBe("paso-44");
  });

  it("markPending y seed manejan la marca del propio historial", () => {
    historial().markPending("q=x");
    expect(historial().pendingKey).toBe("q=x");
    historial().seed("q=y");
    expect(historial()).toMatchObject({ lastKey: "q=y", pendingKey: null });
  });

  it("con las pilas vacías, deshacer y rehacer devuelven null y no tocan el estado", () => {
    expect(historial().pushUndo(busqueda("actual"))).toBeNull();
    expect(historial().pushRedo(busqueda("actual"))).toBeNull();
    expect(historial()).toMatchObject({ past: [], future: [] });
  });

  it("deshacer y rehacer se cancelan, y marcan su destino para que el observador no lo re-apile", () => {
    const [a, b] = [busqueda("a"), busqueda("b")];
    useScopeHistoryStore.setState({ past: [a] });

    expect(historial().pushUndo(b)).toEqual(a);
    expect(historial()).toMatchObject({ past: [], future: [b], pendingKey: scopeKey(a), lastKey: scopeKey(a) });

    expect(historial().pushRedo(a)).toEqual(b);
    expect(historial()).toMatchObject({ past: [a], future: [], pendingKey: scopeKey(b), lastKey: scopeKey(b) });
  });

  it("clear vacía las dos pilas y la marca", () => {
    useScopeHistoryStore.setState({ past: [busqueda("a")], future: [busqueda("b")], pendingKey: "q=a" });
    historial().clear();
    expect(historial()).toMatchObject({ past: [], future: [], pendingKey: null });
  });
});

describe("useScopeHistory", () => {
  const montar = (searchParams: string) => {
    const onUrlUpdate = vi.fn();
    const wrapper = withNuqsTestingAdapter({ searchParams, onUrlUpdate });
    return { ...renderHook(() => useScopeHistory(), { wrapper }), onUrlUpdate };
  };

  it("siembra el primer ámbito sin apilarlo: un deep-link no trae un «deshacer» que lo vacíe", () => {
    const { result } = montar("?q=obras");
    act(() => result.current.undo());
    act(() => result.current.redo());
    expect(result.current).toMatchObject({ canUndo: false, canRedo: false });
    expect(historial().past).toEqual([]);
    expect(historial().lastKey).not.toBeNull();
  });

  it("refleja en canUndo/canRedo lo que hay en las pilas", () => {
    const { result } = montar("?q=obras");
    act(() => useScopeHistoryStore.setState({ past: [busqueda("previo")] }));
    expect(result.current).toMatchObject({ canUndo: true, canRedo: false });
    act(() => useScopeHistoryStore.setState({ future: [busqueda("siguiente")] }));
    expect(result.current.canRedo).toBe(true);
  });

  it.each([
    ["deshacer", "undo", "past", "future"],
    ["rehacer", "redo", "future", "past"],
  ] as const)("%s aplica el ámbito guardado con una sola escritura de URL", async (_caso, accion, origen, destino) => {
    // De una sola escritura y no diez: cada una costaría un refetch.
    const { result, onUrlUpdate } = montar("?q=obras");
    act(() => useScopeHistoryStore.setState({ [origen]: [busqueda("destino")] }));

    await act(async () => result.current[accion]());

    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalledTimes(1));
    expect(onUrlUpdate.mock.calls[0][0].searchParams.get("q")).toBe("destino");
    expect(historial()[origen]).toEqual([]);
    expect(historial()[destino]).toEqual([busqueda("obras")]);
    expect(historial().pendingKey).toBe(scopeKey(busqueda("destino")));
  });

  it("no re-apila el cambio que provocó el propio historial", () => {
    // Se monta con la marca ya puesta: el estado en que queda la app justo
    // después de deshacer. Sin ella, deshacer no avanzaría nunca.
    useScopeHistoryStore.setState({
      past: [busqueda("anterior")],
      pendingKey: scopeKey(busqueda("previo")),
      lastKey: "un-ambito-distinto",
    });

    montar("?q=previo");

    expect(historial()).toMatchObject({ pendingKey: null, lastKey: scopeKey(busqueda("previo")) });
    expect(historial().past).toHaveLength(1);
  });

  describe("la búsqueda tecleada", () => {
    /**
     * El historial observa la URL, y con la espera de la barra
     * (`useValorDiferido`) llega a ella sólo el valor aplicado.
     *
     * Espera corta y relojes reales a propósito: los 300 ms ya los fija
     * `use-valor-diferido.test.ts`. La cola con la que nuqs escribe la URL es
     * global, así que cada test espera a que su última escritura llegue.
     */
    const montarBarra = (conEspera: boolean) => {
      const alEscribirUrl = vi.fn();
      const { result } = renderHook(
        () => {
          const filters = useFilters();
          useScopeHistory();
          const diferido = useValorDiferido(filters.q, filters.setQ, 40);
          return { filters, escribir: conEspera ? diferido.cambiar : filters.setQ };
        },
        // Con memoria: sin ella el adaptador vuelve a la URL inicial en cuanto
        // nuqs vacía su cola, y el ámbito olvida lo escrito.
        { wrapper: withNuqsTestingAdapter({ searchParams: "", hasMemory: true, onUrlUpdate: alEscribirUrl }) },
      );
      return {
        result,
        // Cuerpo de bloque a propósito: `setQ` devuelve una promesa, y un `act`
        // que la recibe sin `await` deja roto el entorno para el resto del fichero.
        teclear: (valor: string) =>
          act(() => {
            result.current.escribir(valor);
          }),
        enLaUrl: (q: string) =>
          waitFor(() => expect(alEscribirUrl.mock.calls.at(-1)?.[0].searchParams.get("q")).toBe(q)),
      };
    };

    it("con la espera, «sap» tecleado de corrido es una sola entrada", async () => {
      const { result, teclear, enLaUrl } = montarBarra(true);

      for (const valor of ["s", "sa", "sap"]) teclear(valor);
      await enLaUrl("sap");

      expect(result.current.filters.q).toBe("sap");
      // Deshacer vuelve al ámbito de antes de buscar, no a «sa».
      expect(historial().past.map((entrada) => entrada.q)).toEqual([""]);
    });

    it("sin ella, cada cambio que llega a la URL es una entrada", async () => {
      const { teclear, enLaUrl } = montarBarra(false);

      for (const valor of ["s", "sa", "sap"]) {
        teclear(valor);
        await enLaUrl(valor);
      }

      expect(historial().past.map((entrada) => entrada.q)).toEqual(["", "s", "sa"]);
    });
  });
});
