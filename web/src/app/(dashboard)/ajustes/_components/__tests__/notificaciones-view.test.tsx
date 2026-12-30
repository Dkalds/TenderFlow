/** Ajustes › Notificaciones (CU-19): solo se ofrece lo que la API dice que tiene efecto. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { respuestaDeContrato } from "@/test/contrato";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import NotificacionesView from "@/app/(dashboard)/ajustes/_components/notificaciones-view";

const RUTA = "/api/v1/me/notification-preferences";
let api: ReturnType<typeof apiDoble>;

function montar(query = "") {
  irA(`/ajustes?vista=notificaciones${query}`);
  render(<NotificacionesView />, { wrapper: conProveedores() });
}

beforeEach(() => {
  const preferencias = respuestaDeContrato(RUTA);
  api = apiDoble({ [`GET ${RUTA}`]: [200, preferencias], [`PUT ${RUTA}`]: [200, preferencias] });
});

describe("Notificaciones", () => {
  it("agrupa los avisos y pinta lo fijado o, si nadie lo tocó, el defecto", async () => {
    montar();
    const grupo = within(await screen.findByRole("region", { name: "Tus oportunidades" }));
    expect(grupo.getByRole("switch", { name: "Te asignan una oportunidad: en la aplicación" })).toBeChecked();
    expect(grupo.getByRole("combobox", { name: "Te asignan una oportunidad: correo" })).toHaveTextContent("Al momento");
    expect(grupo.getByRole("combobox", { name: "Te mencionan en un comentario: correo" })).toHaveTextContent(
      "No avisar",
    );
  });

  it("no ofrece un canal por el que ese aviso no sale; el webhook va aparte, con a quién afecta", async () => {
    montar();
    const fila = within((await screen.findByText("Informe semanal de oportunidades")).closest("li")!);
    expect(fila.getAllByRole("switch")).toHaveLength(1);
    expect(fila.getByText("En la aplicación: no disponible")).toBeInTheDocument();

    expect(screen.getByRole("switch", { name: "Te mencionan en un comentario: webhook" })).toBeChecked();
    expect(screen.getByText(/el envío es de todo el equipo/)).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: "Te asignan una oportunidad: webhook" })).not.toBeInTheDocument();
  });

  it("guarda solo lo que se tocó", async () => {
    montar();
    fireEvent.click(await screen.findByRole("switch", { name: "Te asignan una oportunidad: en la aplicación" }));
    await waitFor(() =>
      expect(api.llamadas(`PUT ${RUTA}`).map(({ cuerpo }) => cuerpo)).toEqual([
        [{ tipo: "pursuit.assigned", canal: "in_app", frecuencia: "off", organization_id: null }],
      ]),
    );
  });

  it("confirma la baja a quien llega desde el correo y limpia la URL", async () => {
    montar("&baja=1");
    expect(await screen.findByText("Ya no recibirás ese correo")).toBeInTheDocument();
    await waitFor(() => expect(window.location.search).toBe("?vista=notificaciones"));
    expect(screen.getByText("Ya no recibirás ese correo")).toBeInTheDocument();
  });
});
