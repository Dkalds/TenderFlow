/**
 * Se sustituye `useQueryClient` por un caché falso en vez de montar un
 * `QueryClient` real: lo que se fija es que la banda sigue al estado del caché,
 * no el temporizador de reintentos (`lib/__tests__/query-retry.test.ts`).
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, act } from "@testing-library/react";
import { ConnectionBanner, hayReintentosEnVuelo, type QueryObservable } from "@/components/connection-banner";
import { ApiError } from "@/lib/api-client";

let queriesDelCache: QueryObservable[] = [];
const oyentes = new Set<() => void>();

vi.mock("@tanstack/react-query", () => ({
  useQueryClient: () => ({
    getQueryCache: () => ({
      getAll: () => queriesDelCache,
      subscribe: (alCambiar: () => void) => {
        oyentes.add(alCambiar);
        return () => oyentes.delete(alCambiar);
      },
    }),
  }),
}));

function query(fetchStatus: string, fetchFailureCount: number): QueryObservable {
  return { state: { fetchStatus, fetchFailureCount } };
}

/** Cambia el caché falso y notifica, como haría React Query. */
function moverCache(queries: QueryObservable[]): void {
  act(() => {
    queriesDelCache = queries;
    oyentes.forEach((oyente) => oyente());
  });
}

beforeEach(() => {
  queriesDelCache = [];
  oyentes.clear();
});

describe("hayReintentosEnVuelo", () => {
  it.each([
    ["una query que ya falló y sigue intentándolo", [query("fetching", 2)], true],
    ["una reintentando entre muchas sanas", [query("idle", 0), query("fetching", 0), query("fetching", 1)], true],
    ["una primera carga normal", [query("fetching", 0)], false],
    ["una query terminada, aunque fallara antes", [query("idle", 3)], false],
    ["una query en pausa (offline), que no es reconectar", [query("paused", 2)], false],
    [
      "un 500 de la API, que está en pie",
      [{ state: { ...query("fetching", 1).state, fetchFailureReason: new ApiError(500, "Internal", "tipo") } }],
      false,
    ],
    ["el caché vacío", [], false],
  ])("%s", (_caso, queries, esperado) => {
    expect(hayReintentosEnVuelo(queries)).toBe(esperado);
  });
});

describe("ConnectionBanner", () => {
  it("aparece con reintentos en vuelo, dice qué pasa sin prometer nada y se retira al recuperarse", () => {
    render(<ConnectionBanner />);
    // La región live preexiste vacía: insertada a la vez que su texto no se anuncia de forma fiable.
    const region = screen.getByRole("status");
    expect(region).toHaveAttribute("aria-live", "polite");
    expect(region).toBeEmptyDOMElement();

    moverCache([query("fetching", 1)]);
    expect(region).toHaveTextContent(/Reconectando… puede tardar unos segundos/);
    // Ni promete ni narra la implementación.
    expect(region).not.toHaveTextContent(/en breve|enseguida|volverá|resuelto|servidor|inactividad/i);
    // Entrada puntual, sin animación en bucle.
    const pastilla = screen.getByTestId("connection-banner");
    expect(pastilla).toHaveClass("animate-in");
    expect(pastilla).not.toHaveClass("animate-spin");
    expect(pastilla).not.toHaveClass("animate-pulse");

    moverCache([query("idle", 1)]);
    expect(region).toBeEmptyDOMElement();
  });
});
