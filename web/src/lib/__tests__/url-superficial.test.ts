import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { queryActual, reemplazarQuery } from "@/lib/url-superficial";

beforeEach(() => {
  window.history.replaceState(null, "", "/mercado?vista=tiempo&ccaa=MD#tabla");
});

afterEach(() => {
  vi.restoreAllMocks();
});

it("queryActual lee la barra de direcciones en cada llamada, no una copia", () => {
  expect(queryActual().get("vista")).toBe("tiempo");
  window.history.replaceState(null, "", "/mercado?vista=cpv");
  expect(queryActual().get("vista")).toBe("cpv");
});

it("reemplazarQuery cambia la query en su sitio: mismo path y fragmento, sin apilar historial", () => {
  const entradas = window.history.length;
  const replaceState = vi.spyOn(window.history, "replaceState");
  const siguiente = queryActual();
  siguiente.set("vista", "organos");

  reemplazarQuery(siguiente);

  expect(window.location.href).toBe(`${window.location.origin}/mercado?vista=organos&ccaa=MD#tabla`);
  expect(window.history.length).toBe(entradas);
  // Estado `null`: con `history.state`, que lleva la marca `__NA` de Next, no se
  // sincronizaría `useSearchParams`.
  expect(replaceState).toHaveBeenCalledExactlyOnceWith(null, "", "/mercado?vista=organos&ccaa=MD#tabla");
});

it("una query vacía no deja un `?` colgando", () => {
  reemplazarQuery(new URLSearchParams());

  expect(window.location.href).toBe(`${window.location.origin}/mercado#tabla`);
});

it("si la URL ya dice eso, no escribe nada", () => {
  const replaceState = vi.spyOn(window.history, "replaceState");

  reemplazarQuery(new URLSearchParams("vista=tiempo&ccaa=MD"));

  expect(replaceState).not.toHaveBeenCalled();
});
