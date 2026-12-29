/**
 * Los dos formularios de reglas con el esquema de `WatchlistRuleBody` (S7.2):
 * el alta rápida y el panel de edición. Se montan sobre la página entera
 * porque el estado del alta vive en `useMiWatchlist`.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn() }),
}));

import MiWatchlistPage from "@/app/(dashboard)/mi-watchlist/page";

const RULE = {
  id: 42,
  nombre: "SAP",
  keyword: "SAP",
  cpv: null,
  min_importe: null,
  ccaa: null,
  frequency: "daily" as const,
  active: true,
  match_count: 7,
  email: null,
};

const peticiones: Array<{ method: string; url: string; body: Record<string, unknown> }> = [];

function montar() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (entrada: string | Request, init?: RequestInit) => {
      // `apiGet` (openapi-fetch) llama con un `Request`; `fetchWithAuth`, con la ruta.
      const url = entrada instanceof Request ? new URL(entrada.url).pathname : entrada;
      const method = init?.method ?? "GET";
      if (method !== "GET") {
        peticiones.push({ method, url, body: init?.body ? JSON.parse(String(init.body)) : {} });
      }
      // Sin equipos: la organización activa es la personal, que resuelve el backend.
      if (url === "/api/v1/organizations") return { ok: true, status: 200, json: async () => [] };
      const cuerpo = url === "/api/v1/watchlist/rules" && method === "GET" ? { items: [RULE] } : { items: [] };
      return { ok: true, status: 200, json: async () => cuerpo };
    }),
  );
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <MiWatchlistPage />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

/** Con reglas creadas, el alta nace plegada en cuanto se sabe que las hay. */
async function abrirAlta() {
  await screen.findByRole("heading", { name: "Reglas (1)" });
  fireEvent.click(screen.getByRole("button", { name: "Nueva regla de seguimiento" }));
  await screen.findByLabelText("Palabra clave");
}

/** «Añadir regla» espera a saber la organización activa: se pulsa cuando se puede. */
async function pulsarAnadir() {
  const boton = screen.getByRole("button", { name: /Añadir regla/ });
  await waitFor(() => expect(boton).toBeEnabled());
  fireEvent.click(boton);
}

afterEach(() => {
  peticiones.length = 0;
  vi.unstubAllGlobals();
});

describe("Nueva regla", () => {
  it("un importe negativo se explica debajo del campo y no crea nada", async () => {
    montar();
    await abrirAlta();
    fireEvent.change(screen.getByLabelText("Palabra clave"), { target: { value: "SAP" } });
    const importe = screen.getByLabelText("Importe mínimo");
    fireEvent.change(importe, { target: { value: "-5" } });
    await pulsarAnadir();

    const error = await screen.findByText(/Escribe un importe en euros/);
    expect(error).toHaveAttribute("id", "wl-importe-error");
    expect(importe).toHaveAttribute("aria-describedby", "wl-importe-error");
    expect(peticiones).toEqual([]);
  });

  it("Enter sin ningún criterio avisa en el campo en vez de callar", async () => {
    montar();
    await abrirAlta();
    const keyword = screen.getByLabelText("Palabra clave");
    fireEvent.keyDown(keyword, { key: "Enter" });

    expect(await screen.findByText("Escribe una palabra clave o elige otro criterio.")).toHaveAttribute(
      "id",
      "wl-keyword-error",
    );
    expect(keyword).toHaveAttribute("aria-invalid", "true");
    expect(peticiones).toEqual([]);
  });

  it("crea con las claves del DTO y vacía el formulario", async () => {
    montar();
    await abrirAlta();
    const keyword = screen.getByLabelText("Palabra clave");
    fireEvent.change(keyword, { target: { value: " SAP " } });
    fireEvent.change(screen.getByLabelText("Importe mínimo"), { target: { value: "1500.5" } });
    await pulsarAnadir();

    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({
      method: "POST",
      url: "/api/v1/watchlist/rules",
      body: { nombre: "SAP", keyword: "SAP", cpv: null, min_importe: 1500.5, frequency: "daily" },
    });
    await waitFor(() => expect(keyword).toHaveValue(""));
  });
});

// Abrir el Sheet de Radix y rellenarlo pasa de los 5 s por defecto cuando la
// suite entera corre en paralelo; aislado tarda ~1 s.
describe("Editar regla", { timeout: 20_000 }, () => {
  async function abrirEdicion() {
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Editar regla" }));
    return within(await screen.findByRole("dialog"));
  }

  it("un plazo fuera de 0-365 no se guarda y su error va antes que la nota", async () => {
    const dialogo = await abrirEdicion();
    const plazo = dialogo.getByLabelText("Plazo mínimo (días)");
    fireEvent.change(plazo, { target: { value: "400" } });
    fireEvent.click(dialogo.getByRole("button", { name: "Guardar cambios" }));

    expect(await dialogo.findByText("Escribe un número entero entre 0 y 365.")).toHaveAttribute(
      "id",
      "edit-wl-plazo-error",
    );
    expect(plazo).toHaveAttribute("aria-describedby", "edit-wl-plazo-error edit-wl-plazo-ayuda");
    expect(peticiones).toEqual([]);

    // Tras el primer intento revalida al escribir: corregirlo quita el error.
    fireEvent.change(plazo, { target: { value: "15" } });
    await waitFor(() => expect(dialogo.queryByText(/número entero entre 0 y 365/)).toBeNull());
    expect(plazo).toHaveAttribute("aria-describedby", "edit-wl-plazo-ayuda");

    fireEvent.click(dialogo.getByRole("button", { name: "Guardar cambios" }));
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({ method: "PUT", body: { keyword: "SAP", plazo_min_dias: 15 } });
  });

  it("un rango al revés no se guarda y se explica en su extremo final", async () => {
    const dialogo = await abrirEdicion();
    const escribe = (campo: string, value: string) =>
      fireEvent.change(dialogo.getByLabelText(campo), { target: { value } });
    // Leído como 500 €, este rango pasaría por bueno.
    escribe("Importe mínimo", "500.000");
    escribe("Importe máximo", "100000");
    escribe("Cierra desde", "2027-12-31");
    escribe("Cierra hasta", "2027-01-01");
    fireEvent.click(dialogo.getByRole("button", { name: "Guardar cambios" }));

    expect(await dialogo.findByText("El máximo no puede ser menor que el mínimo.")).toHaveAttribute(
      "id",
      "edit-wl-importe-max-error",
    );
    expect(dialogo.getByText("La fecha final no puede ser anterior a la inicial.")).toHaveAttribute(
      "id",
      "edit-wl-cierre-hasta-error",
    );
    expect(peticiones).toEqual([]);

    escribe("Importe máximo", "900000");
    escribe("Cierra hasta", "2028-01-31");
    fireEvent.click(dialogo.getByRole("button", { name: "Guardar cambios" }));
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({
      method: "PUT",
      body: { min_importe: 500000, max_importe: 900000, cierre_desde: "2027-12-31", cierre_hasta: "2028-01-31" },
    });
  });

  it("al cerrar, el foco vuelve al botón que abrió la hoja", async () => {
    montar();
    const editar = await screen.findByRole("button", { name: "Editar regla" });
    editar.focus();
    fireEvent.click(editar);
    const dialogo = within(await screen.findByRole("dialog"));
    expect(editar).not.toHaveFocus();

    fireEvent.click(dialogo.getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(editar).toHaveFocus());
  });

  it("«Probar regla» también valida antes de preguntar", async () => {
    const dialogo = await abrirEdicion();
    // `type="number"`: el navegador ya descarta lo que no es un número, así
    // que lo que llega al esquema y hay que parar es el signo.
    fireEvent.change(dialogo.getByLabelText("Importe mínimo"), { target: { value: "-1" } });
    fireEvent.click(dialogo.getByRole("button", { name: /Probar regla/ }));

    expect(await dialogo.findByText(/Escribe un importe en euros/)).toHaveAttribute("id", "edit-wl-importe-error");
    expect(peticiones).toEqual([]);
  });
});
