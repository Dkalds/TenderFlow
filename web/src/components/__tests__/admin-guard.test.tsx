import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { AdminGuard } from "@/components/admin-guard";
import { SessionProvider } from "@/lib/auth";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { apiResponde } from "@/test/respuesta-api";

const { push } = vi.hoisted(() => ({ push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/admin" }));

const YO = respuestaDeContrato("/api/v1/auth/me");
const CONTENIDO = "Contenido de administración";

const pintar = () =>
  render(
    <SessionProvider>
      <AdminGuard>
        <p>{CONTENIDO}</p>
      </AdminGuard>
    </SessionProvider>,
    { wrapper: conProveedores() },
  );

afterEach(() => {
  vi.unstubAllGlobals();
  push.mockReset();
});

describe("AdminGuard", () => {
  it("a quien administra le pinta el contenido", async () => {
    apiResponde(200, { ...YO, is_admin: true });
    pintar();
    expect(await screen.findByText(CONTENIDO)).toBeInTheDocument();
  });

  it("a quien no administra le dice que el acceso es restringido", async () => {
    apiResponde(200, { ...YO, user_id: 2, is_admin: false });
    pintar();
    expect(await screen.findByText("Acceso restringido")).toBeInTheDocument();
    expect(screen.queryByText(CONTENIDO)).toBeNull();
  });

  it("sin sesión (401) manda a /login", async () => {
    apiResponde(401, { detail: "Unauthorized" });
    pintar();
    await waitFor(() => expect(push).toHaveBeenCalledWith("/login"));
  });

  it("si /auth/me falla (5xx) pinta el error con Reintentar y no manda a /login", async () => {
    apiResponde(503, { detail: "Arrancando" });
    pintar();
    expect(await screen.findByText("No se pudo comprobar tu sesión")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /reintentar/i })).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
    expect(screen.queryByText(CONTENIDO)).toBeNull();
  });

  it("mientras la sesión se resuelve pinta el esqueleto de la casa, no el `animate-pulse` de shadcn", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => new Promise(() => {})),
    );
    const { container } = pintar();
    expect(container.querySelector('[data-slot="skeleton"]')).not.toBeNull();
    expect(container.querySelector(".animate-pulse")).toBeNull();
  });
});
