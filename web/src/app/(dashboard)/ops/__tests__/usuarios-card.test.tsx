import { describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { TIPO_REAUTENTICACION } from "@/lib/reautenticacion";
import { respuestaDeContrato } from "@/test/contrato";
import { respuesta } from "@/test/respuesta-api";
import { escrituras, montarOps, pedidas } from "./montar-ops";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { UsuariosCard } from "../_components/administracion/usuarios-card";

// yo@tf.es (id 1, administrador), ana@tf.es (id 2) y baja@tf.es (id 3, desactivada).
const USUARIOS = respuestaDeContrato("/api/v1/admin/users");
// La sesión es la de yo@tf.es: `user_id` llega como número, igual que `id` en la lista.
const montar = (usuarios: unknown = USUARIOS) =>
  montarOps(<UsuariosCard />, (_url, metodo) => (metodo === "GET" ? usuarios : { status: "ok" }), true);

async function fila(email: string) {
  return within((await screen.findByText(email)).closest("tr")!);
}

describe("UsuariosCard", () => {
  it("cada fila dice su estado y con qué entra, y ofrece solo lo que la API acepta", async () => {
    const fetchMock = montar();
    const yo = await fila("yo@tf.es");
    const ana = await fila("ana@tf.es");
    const baja = await fila("baja@tf.es");

    const lista = pedidas(fetchMock).find((url) => url.startsWith("/api/v1/admin/users"));
    expect(lista).toContain("include_deactivated=true");

    expect(yo.getByText("Tu cuenta")).toBeInTheDocument();
    expect(yo.getByText("Contraseña")).toBeInTheDocument();
    expect(yo.getAllByRole("button").map((b) => b.textContent)).toEqual(["Ver ficha"]);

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
    const fetchMock = montar();
    const usuario = await fila(email);
    const rotulo = accion[0].toUpperCase() + accion.slice(1);

    fireEvent.click(usuario.getByRole("button", { name: `${rotulo} a ${email}` }));
    expect(escrituras(fetchMock)).toEqual([]);
    expect(usuario.queryAllByText(/no se puede deshacer/)).toHaveLength(accion === "anonimizar" ? 1 : 0);

    fireEvent.click(usuario.getByRole("button", { name: `Confirmar: ${accion} a ${email}` }));
    await waitFor(() => expect(escrituras(fetchMock)).toEqual([[metodo, `/api/v1/admin/users/${ruta}`, cuerpo]]));
  });

  it.each([
    [
      "si pide volver a entrar, lo ofrece junto a la acción",
      respuesta(403, { type: TIPO_REAUTENTICACION, detail: "Reauthenticate before performing this operation." }),
      () => screen.findByRole("button", { name: "Volver a entrar" }),
    ],
    [
      "si la API se niega, su motivo se queda junto a la acción",
      respuesta(409, { detail: "Es la única persona propietaria de «Norte»." }),
      () => screen.findByText("Es la única persona propietaria de «Norte»."),
    ],
  ])("%s, y al cancelar se va", async (_caso, negativa, aviso) => {
    montarOps(<UsuariosCard />, (_url, metodo) => (metodo === "GET" ? USUARIOS : negativa), true);
    const baja = await fila("baja@tf.es");
    fireEvent.click(baja.getByRole("button", { name: "Anonimizar a baja@tf.es" }));
    fireEvent.click(baja.getByRole("button", { name: "Confirmar: anonimizar a baja@tf.es" }));

    expect(await aviso()).toBeInTheDocument();
    expect(screen.queryByText(/Reauthenticate/)).not.toBeInTheDocument();
    fireEvent.click(baja.getByRole("button", { name: "Cancelar" }));
    fireEvent.click(baja.getByRole("button", { name: "Anonimizar a baja@tf.es" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("cancelar deja la fila como estaba", async () => {
    const fetchMock = montar();
    const ana = await fila("ana@tf.es");

    fireEvent.click(ana.getByRole("button", { name: "Hacer administrador a ana@tf.es" }));
    fireEvent.click(ana.getByRole("button", { name: "Cancelar" }));

    expect(ana.getByRole("button", { name: "Hacer administrador a ana@tf.es" })).toBeInTheDocument();
    expect(escrituras(fetchMock)).toEqual([]);
  });

  it("una cuenta anonimizada se nombra por su número y solo ofrece su ficha", async () => {
    montar([{ ...(USUARIOS as object[])[2], id: 8, email: null, display_name: null }]);

    const botones = (await fila("Cuenta anonimizada #8")).getAllByRole("button");
    expect(botones.map((b) => b.textContent)).toEqual(["Ver ficha"]);
  });

  it("«Ver ficha» pide la de esa persona, y al cerrarla no queda abierta", async () => {
    const fetchMock = montarOps(
      <UsuariosCard />,
      (url) =>
        url.startsWith("/api/v1/admin/users/2") ? respuestaDeContrato("/api/v1/admin/users/{user_id}") : USUARIOS,
      true,
    );
    const ana = await fila("ana@tf.es");
    expect(pedidas(fetchMock)).not.toContain("/api/v1/admin/users/2");

    fireEvent.click(ana.getByRole("button", { name: "Ver ficha de ana@tf.es" }));
    const panel = await screen.findByRole("dialog", { name: "Ana" });
    expect(within(panel).getByText("No puede entrar")).toBeInTheDocument();

    fireEvent.click(within(panel).getByRole("button", { name: "Cerrar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("dice a quién no se le escribe y por qué, y deja volver a escribirle", async () => {
    const [yo, ana, baja] = USUARIOS as object[];
    const fetchMock = montar([yo, { ...ana, correo_suspendido: "rebote" }, baja]);
    const fana = await fila("ana@tf.es");

    expect(fana.getByText("Correo suspendido: su dirección rebota")).toBeInTheDocument();
    expect(screen.getAllByText(/Correo suspendido/)).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: /Volver a escribir a/ })).toHaveLength(1);

    fireEvent.click(fana.getByRole("button", { name: "Volver a escribir a ana@tf.es" }));
    fireEvent.click(fana.getByRole("button", { name: "Confirmar: volver a escribir a ana@tf.es" }));
    await waitFor(() =>
      expect(escrituras(fetchMock)).toEqual([
        ["POST", "/api/v1/admin/users/2/deactivate", { action: "restore_email" }],
      ]),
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
