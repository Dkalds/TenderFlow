import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { SessionProvider } from "@/lib/auth";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { UsuariosCard } from "../_components/administracion/usuarios-card";

// yo@tf.es (id 1, administrador), ana@tf.es (id 2) y baja@tf.es (id 3, desactivada).
const USUARIOS = respuestaDeContrato("/api/v1/admin/users");
// La sesión es la de yo@tf.es: `user_id` llega como número, igual que `id` en la lista.
const YO = respuestaDeContrato("/api/v1/auth/me");

function montar(usuarios: unknown = USUARIOS) {
  const fetchMock = vi.fn(async (...call: unknown[]) => {
    if (callUrl(call).startsWith("/api/v1/auth/me")) return jsonResponse(YO);
    return jsonResponse(callMethod(call) === "GET" ? usuarios : { status: "ok" });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(
    <SessionProvider>
      <UsuariosCard />
    </SessionProvider>,
    { wrapper: conProveedores() },
  );
  const escrituras = () =>
    fetchMock.mock.calls
      .filter((c) => callMethod(c) !== "GET")
      .map((c) => [callMethod(c), callUrl(c), JSON.parse(String((c[1] as RequestInit).body))]);
  return { fetchMock, escrituras };
}

async function fila(email: string) {
  return within((await screen.findByText(email)).closest("tr")!);
}

afterEach(() => vi.unstubAllGlobals());

describe("UsuariosCard", () => {
  it("cada fila dice su estado y con qué entra, y ofrece solo lo que la API acepta", async () => {
    const { fetchMock } = montar();
    const yo = await fila("yo@tf.es");
    const ana = await fila("ana@tf.es");
    const baja = await fila("baja@tf.es");

    const lista = fetchMock.mock.calls.find((c) => callUrl(c).startsWith("/api/v1/admin/users"));
    expect(lista && callUrl(lista)).toContain("include_deactivated=true");

    expect(yo.getByText("Tu cuenta")).toBeInTheDocument();
    expect(yo.getByText("Contraseña")).toBeInTheDocument();
    expect(yo.queryByRole("button")).not.toBeInTheDocument();

    expect(ana.getByText("Google")).toBeInTheDocument();
    expect(ana.queryByRole("button", { name: /Anonimizar/ })).not.toBeInTheDocument();

    expect(baja.getByText("Desactivado")).toBeInTheDocument();
    expect(baja.queryByRole("button", { name: /Desactivar a/ })).not.toBeInTheDocument();
  });

  it.each([
    ["hacer administrador", "ana@tf.es", "PUT", "2/admin", { is_admin: true }],
    ["desactivar", "ana@tf.es", "POST", "2/deactivate", { action: "deactivate" }],
    ["reactivar", "baja@tf.es", "POST", "3/deactivate", { action: "reactivate" }],
    ["anonimizar", "baja@tf.es", "POST", "3/deactivate", { action: "anonymize" }],
  ])("«%s» a %s no se ejecuta hasta confirmar", async (accion, email, metodo, ruta, cuerpo) => {
    const { escrituras } = montar();
    const usuario = await fila(email);
    const rotulo = accion[0].toUpperCase() + accion.slice(1);

    fireEvent.click(usuario.getByRole("button", { name: `${rotulo} a ${email}` }));
    expect(escrituras()).toEqual([]);
    expect(usuario.queryAllByText(/no se puede deshacer/)).toHaveLength(accion === "anonimizar" ? 1 : 0);

    fireEvent.click(usuario.getByRole("button", { name: `Confirmar: ${accion} a ${email}` }));
    await waitFor(() => expect(escrituras()).toEqual([[metodo, `/api/v1/admin/users/${ruta}`, cuerpo]]));
  });

  it("cancelar deja la fila como estaba", async () => {
    const { escrituras } = montar();
    const ana = await fila("ana@tf.es");

    fireEvent.click(ana.getByRole("button", { name: "Hacer administrador a ana@tf.es" }));
    fireEvent.click(ana.getByRole("button", { name: "Cancelar" }));

    expect(ana.getByRole("button", { name: "Hacer administrador a ana@tf.es" })).toBeInTheDocument();
    expect(escrituras()).toEqual([]);
  });

  it("una cuenta anonimizada se nombra por su número y no ofrece acciones", async () => {
    montar([{ ...(USUARIOS as object[])[2], id: 8, email: null, display_name: null }]);

    expect((await fila("Cuenta anonimizada #8")).queryByRole("button")).not.toBeInTheDocument();
  });

  it("dice a quién no se le escribe y por qué, y deja volver a escribirle", async () => {
    const [yo, ana, baja] = USUARIOS as object[];
    const { escrituras } = montar([yo, { ...ana, correo_suspendido: "rebote" }, baja]);
    const fana = await fila("ana@tf.es");

    expect(fana.getByText("Correo suspendido: su dirección rebota")).toBeInTheDocument();
    expect(screen.getAllByText(/Correo suspendido/)).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Volver a escribir a/ })).toHaveLength(1);

    fireEvent.click(fana.getByRole("button", { name: "Volver a escribir a ana@tf.es" }));
    fireEvent.click(fana.getByRole("button", { name: "Confirmar: volver a escribir a ana@tf.es" }));
    await waitFor(() =>
      expect(escrituras()).toEqual([["POST", "/api/v1/admin/users/2/deactivate", { action: "restore_email" }]]),
    );
  });

  it("busca por correo o por nombre", async () => {
    montar();
    await fila("ana@tf.es");

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "ANA" } });
    expect(screen.getByText("ana@tf.es")).toBeInTheDocument();
    expect(screen.queryByText("yo@tf.es")).not.toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "nadie" } });
    expect(screen.getByText("Nadie coincide con la búsqueda.")).toBeInTheDocument();
  });
});
