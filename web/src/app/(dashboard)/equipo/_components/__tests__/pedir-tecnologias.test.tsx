/** Qué vende la empresa, preguntado en el Radar y el Resumen: quién contesta y qué se guarda (CU-10). */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { toast } from "@/lib/toast";
import { useOrganizationStore } from "@/lib/organization-store";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";
import { PedirTecnologias } from "../pedir-tecnologias";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const AJUSTES = "/api/v1/organizations/7/settings";
const MIEMBROS = "GET /api/v1/organizations/7/members";
const DISPONIBLES = ["CIBERSEGURIDAD", "ORACLE", "SAP"];
const persona = (user_id: number, role: string, display_name: string, status = "active") => ({
  user_id,
  role,
  display_name,
  status,
  created_at: `2026-01-0${user_id}`,
});
const EQUIPO = [
  persona(1, "member", "Eva Gil"),
  persona(2, "admin", "Luis Pardo"),
  persona(3, "owner", "Ana Ruiz"),
  persona(4, "admin", "Ya No Está", "removed"),
];

const onGuardado = vi.fn();

function montar(role: string, cambios: Parameters<typeof apiDoble>[0] = {}) {
  const api = apiDoble({
    "GET /api/v1/organizations": [200, [{ id: 7, name: "Acme", role, is_personal: false }]],
    [MIEMBROS]: [200, EQUIPO],
    [`GET ${AJUSTES}`]: [200, { organization_id: 7, tecnologias: [], tecnologias_disponibles: DISPONIBLES }],
    [`PUT ${AJUSTES}`]: [200, { organization_id: 7 }],
    ...cambios,
  });
  render(<PedirTecnologias onGuardado={onGuardado} />, { wrapper: conProveedores() });
  return api;
}
const abrir = async () => fireEvent.click(await screen.findByRole("button", { name: "Elegir qué vendes" }));
const casilla = (name: string) => screen.findByRole("checkbox", { name });

beforeEach(() => {
  onGuardado.mockClear();
  useOrganizationStore.setState({ activeOrganizationId: 7 });
});

describe("quien administra el equipo", () => {
  it.each(["owner", "admin"])("lo elige ahí mismo (%s): nada viene marcado y se guarda solo eso", async (rol) => {
    const api = montar(rol);
    await abrir();
    await casilla("SAP");
    for (const una of screen.getAllByRole("checkbox")) expect(una).not.toBeChecked();
    const guardar = screen.getByRole("button", { name: "Guardar" });
    expect(guardar).toBeDisabled();

    fireEvent.click(await casilla("SAP"));
    fireEvent.click(await casilla("Ciberseguridad"));
    fireEvent.click(guardar);
    await waitFor(() => expect(onGuardado).toHaveBeenCalledOnce());
    expect(api.llamadas(`PUT ${AJUSTES}`).map(({ cuerpo }) => cuerpo)).toEqual([
      { tecnologias: ["CIBERSEGURIDAD", "SAP"] },
    ]);
    expect(toast.success).toHaveBeenCalled();
  });

  it("si ya había alguna guardada sale marcada: guardar otra no la borra", async () => {
    const guardadas = { organization_id: 7, tecnologias: ["ORACLE"], tecnologias_disponibles: DISPONIBLES };
    const api = montar("owner", { [`GET ${AJUSTES}`]: [200, guardadas] });
    await abrir();
    expect(await casilla("Oracle")).toBeChecked();
    fireEvent.click(await casilla("SAP"));
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(onGuardado).toHaveBeenCalled());
    expect(api.llamadas(`PUT ${AJUSTES}`)[0].cuerpo).toEqual({ tecnologias: ["ORACLE", "SAP"] });
  });

  it("si no se guarda, lo marcado sigue ahí", async () => {
    const api = montar("owner", { [`PUT ${AJUSTES}`]: [500, { detail: "fallo" }] });
    await abrir();
    fireEvent.click(await casilla("SAP"));
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(api.llamadas(`PUT ${AJUSTES}`)).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Guardar" })).toBeEnabled());
    expect(await casilla("SAP")).toBeChecked();
    expect(onGuardado).not.toHaveBeenCalled();
  });

  it("si la lista no carga lo dice, y se puede repetir", async () => {
    const api = montar("owner", { [`GET ${AJUSTES}`]: [500, { detail: "fallo" }] });
    await abrir();
    await screen.findByText("No se pudo cargar la lista de tecnologías");
    api.respuestas[`GET ${AJUSTES}`] = [200, { organization_id: 7, tecnologias_disponibles: DISPONIBLES }];
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(await casilla("SAP")).not.toBeChecked();
  });

  it("plegarlo para mirar la lista no borra lo marcado", async () => {
    montar("owner");
    await abrir();
    fireEvent.click(await casilla("SAP"));
    await abrir();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await abrir();
    expect(await casilla("SAP")).toBeChecked();
  });

  it("el correo se anuncia por lo que va a salir: con seis, de las cinco primeras", async () => {
    const seis = ["CIBERSEGURIDAD", "ERP", "MICROSOFT", "ORACLE", "REDES", "SAP"];
    montar("owner", {
      [`GET ${AJUSTES}`]: [200, { organization_id: 7, tecnologias: seis, tecnologias_disponibles: seis }],
    });
    await abrir();
    const nota = await screen.findByText(/^El Radar se queda con lo que marques/);
    expect(nota).toHaveTextContent("para todo el equipo. Cada mañana, un correo con lo nuevo de las cinco primeras.");
    fireEvent.click(await casilla("SAP"));
    expect(nota).toHaveTextContent("lo nuevo de esto.");
  });

  it("en el espacio personal no habla de un equipo", async () => {
    montar("owner", {
      "GET /api/v1/organizations": [200, [{ id: 7, name: "Noa", role: "owner", is_personal: true }]],
    });
    await abrir();
    expect(await screen.findByText("El Radar se queda con lo que marques.")).toBeInTheDocument();
  });

  it("si no se sabe la organización no ofrece una lista que no va a llegar", async () => {
    useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
    const api = montar("owner", { "GET /api/v1/organizations": [200, []] });
    await waitFor(() => expect(api.llamadas("GET /api/v1/organizations")).toHaveLength(1));
    expect(await screen.findByRole("note")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("quien no lo puede guardar", () => {
  it("con «Solo lectura» lee a quién pedírselo, sin ningún enlace ni botón", async () => {
    montar("viewer");
    expect(
      await screen.findByText(/Pide a quien administra tu equipo \(Ana o Luis\) que lo elija en Equipo\.$/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("un miembro lee lo mismo, y su perfil, que sí puede guardar, dice que cuenta solo para él", async () => {
    montar("member");
    expect(await screen.findByText(/\(Ana o Luis\) que lo elija en Equipo\. O completa tu perfil/)).toHaveTextContent(
      "cuenta solo para ti",
    );
    expect(screen.getByRole("link", { name: "Completar mi perfil" })).toHaveAttribute("href", "/mi-perfil");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("sin la lista del equipo lo dice igual, sin nombres", async () => {
    montar("viewer", { [MIEMBROS]: [500, { detail: "fallo" }] });
    expect(await screen.findByText(/Pide a quien administra tu equipo que lo elija en Equipo\.$/)).toBeInTheDocument();
  });
});
