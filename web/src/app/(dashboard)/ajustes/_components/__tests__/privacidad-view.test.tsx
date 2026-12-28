import * as React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { onlineManager, QueryClientProvider } from "@tanstack/react-query";
import { crearQueryClientDePrueba } from "@/test/query-client";

vi.mock("@/lib/toast", () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}));

const session = { user: { email: "ana@example.test" }, isLoading: false };
vi.mock("@/lib/auth", () => ({ useSession: () => session }));

import PrivacidadView from "@/app/(dashboard)/ajustes/_components/privacidad-view";

function renderVista() {
  return render(
    <QueryClientProvider client={crearQueryClientDePrueba()}>
      <PrivacidadView />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  onlineManager.setOnline(true);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** Lo que tenía `/mi-cuenta`, que redirige a `/ajustes?vista=privacidad` (C7.5). */
describe("Privacidad", () => {
  it.each([
    [
      "ofrece volver a entrar si la sesión es antigua",
      403,
      { type: "https://licitaciones-sap/errors/reauthentication-required", detail: "Reauthenticate" },
      /Vuelve a entrar para eliminar tu cuenta/,
    ],
    [
      "nombra la organización que se quedaría sin dueño",
      409,
      { detail: "Eres la única persona propietaria de «Norte». Traspasa la propiedad antes." },
      /Eres la única persona propietaria de «Norte»/,
    ],
  ])("el borrado rechazado %s", async (_caso, status, cuerpo, esperado) => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify(cuerpo), { status, headers: { "Content-Type": "application/json" } }),
        ),
    );
    renderVista();
    fireEvent.change(screen.getByLabelText(/para confirmar/), { target: { value: "ana@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: /Eliminar mi cuenta definitivamente/ }));

    expect(await screen.findByText(esperado)).toBeInTheDocument();
  });

  it("ofrece el export de datos, que antes solo se alcanzaba con curl", () => {
    renderVista();
    expect(screen.getByRole("button", { name: /Descargar mis datos/ })).toBeInTheDocument();
  });

  it("el borrado está bloqueado hasta escribir el email exacto", () => {
    // Es irreversible y anonimiza todo el histórico: un "¿estás seguro?" de un
    // clic no es confirmación suficiente.
    renderVista();
    const boton = screen.getByRole("button", { name: /Eliminar mi cuenta definitivamente/ });
    expect(boton).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/para confirmar/), {
      target: { value: "otra@example.test" },
    });
    expect(boton).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/para confirmar/), {
      target: { value: "ana@example.test" },
    });
    expect(boton).toBeEnabled();
  });

  it("advierte de que el borrado no se puede deshacer", () => {
    renderVista();
    expect(screen.getByText(/No se puede deshacer/)).toBeInTheDocument();
    // Qué se borra y qué queda, sin prometer de más.
    expect(screen.getByText(/las copias que añadiste a tus oportunidades/)).toBeInTheDocument();
    expect(screen.getByText(/Los demás adjuntos de tus oportunidades no se borran/)).toBeInTheDocument();
  });

  /** Monta la vista con otra consulta viva, como la campana, y elimina la cuenta. */
  function eliminarCon(respuesta: Response) {
    const consulta = vi.fn().mockResolvedValue(1);
    const irA = vi.fn();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta));
    vi.stubGlobal("location", {
      pathname: "/ajustes",
      set href(destino: string) {
        irA(destino);
      },
    });
    const cliente = crearQueryClientDePrueba();
    render(
      <QueryClientProvider client={cliente}>
        <PrivacidadView />
      </QueryClientProvider>,
    );
    fireEvent.change(screen.getByLabelText(/para confirmar/), { target: { value: "ana@example.test" } });
    fireEvent.click(screen.getByRole("button", { name: /Eliminar mi cuenta definitivamente/ }));
    return { cliente, consulta, irA };
  }
  const json = (cuerpo: object, status = 200) =>
    new Response(JSON.stringify(cuerpo), { status, headers: { "Content-Type": "application/json" } });

  it("si quedan documentos sin borrar lo dice y no se va a /login hasta que la persona quiera", async () => {
    const message = "Quedan documentos de tu biblioteca personal sin borrar (2).";
    const { cliente, consulta, irA } = eliminarCon(json({ status: "ok", message, documentos_sin_borrar: 2 }));

    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Eliminar mi cuenta definitivamente/ })).not.toBeInTheDocument();
    // La sesión ya no existe: una consulta de fondo daría 401 y la sacaría de aquí.
    void cliente.fetchQuery({ queryKey: ["campana"], queryFn: consulta });
    await Promise.resolve();
    expect(consulta).not.toHaveBeenCalled();
    expect(irA).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Salir" }));
    expect(irA).toHaveBeenCalledWith("/login");
  });

  it("si se borró todo, va a /login directamente", async () => {
    const { irA } = eliminarCon(json({ status: "ok", message: "Listo.", documentos_sin_borrar: 0 }));
    await waitFor(() => expect(irA).toHaveBeenCalledWith("/login"));
  });

  it("si el borrado se rechaza, el resto de la pantalla vuelve a consultar", async () => {
    const { cliente, consulta } = eliminarCon(json({ detail: "Traspasa la propiedad." }, 409));
    expect(await screen.findByText(/Traspasa la propiedad/)).toBeInTheDocument();
    await cliente.fetchQuery({ queryKey: ["campana"], queryFn: consulta });
    expect(consulta).toHaveBeenCalled();
  });

  it("el borrado viaja con CSRF y con la confirmación que exige la API", async () => {
    // Regresión O0.7: el botón hacía `fetch("/api/v1/me", {method:"DELETE"})` a
    // pelo. `DELETE /me` cuelga de `require_recent_session` → `require_any_auth`,
    // que devuelve 403 «CSRF token mismatch» a toda mutación por cookie sin
    // `X-CSRF-Token`, y además exige cuerpo `{"confirmation":"DELETE"}`
    // (`DeleteMyDataRequest`). Sin las dos cosas el botón no borraba nada.
    document.cookie = "csrf_token=tok-123";
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    renderVista();
    fireEvent.change(screen.getByLabelText(/para confirmar/), {
      target: { value: "ana@example.test" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Eliminar mi cuenta definitivamente/ }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/me");
    expect(init.method).toBe("DELETE");
    expect((init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok-123");
    expect(JSON.parse(init.body as string)).toEqual({ confirmation: "DELETE" });
  });

  it("no pide confirmación de borrado si no hay sesión con email", () => {
    const original = session.user;
    // @ts-expect-error — se fuerza el caso de sesión sin email.
    session.user = null;
    renderVista();
    expect(screen.queryByRole("button", { name: /Eliminar mi cuenta definitivamente/ })).not.toBeInTheDocument();
    session.user = original;
  });
});
