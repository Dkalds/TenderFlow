// F3.2 — la pestaña «Contra mí».
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));

vi.mock("@/lib/api-client", () => ({ fetchWithAuth }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 21,
  useOrganizacionPersonal: () => false,
}));

import { CompanyContraMi } from "../company-contra-mi";

const GANARON = {
  licitacion_id: "ES-1",
  titulo: "Soporte SAP S/4HANA",
  organo_contratacion: "Ayuntamiento de Madrid",
  fecha: "2026-05-01",
  importe: 200000,
  resultado: "ellos_ganaron",
  nuestra_baja: 0.1,
  precio_registrado: true,
  baja_ganadora: 0.15,
};
const PERDIMOS = {
  licitacion_id: "ES-2",
  titulo: "Mantenimiento SAP",
  organo_contratacion: null,
  fecha: null,
  importe: null,
  resultado: "perdimos",
  nuestra_baja: null,
  precio_registrado: false,
  baja_ganadora: null,
};
const GANAMOS = {
  ...GANARON,
  licitacion_id: "ES-3",
  titulo: "Migración SAP",
  resultado: "ganamos",
  nuestra_baja: 0.2,
  baja_ganadora: 0.2,
};

function pintar(respuesta: Record<string, unknown> = {}, empresaIds?: number[]) {
  fetchWithAuth.mockResolvedValue({
    empresa_key: "42",
    n: 3,
    ventana: "últimos 24 meses",
    sin_nif_propio: false,
    batallas: [GANARON, PERDIMOS, GANAMOS],
    ...respuesta,
  });
  render(<CompanyContraMi empresaKey="42" empresaIds={empresaIds} />, { wrapper: conProveedores() });
}

const URL_24 = "/api/v1/competitive/empresas/42/contra-mi?meses=24&organization_id=21";

describe("CompanyContraMi", () => {
  it("pide los cruces de la organización activa y separa «ganaron ellos» de «perdimos»", async () => {
    pintar();

    expect(await screen.findByText("Soporte SAP S/4HANA")).toBeInTheDocument();
    expect(fetchWithAuth).toHaveBeenCalledWith(URL_24);
    for (const texto of [
      "Ganaron ellos",
      "Perdimos",
      "Ganamos",
      // La fila sin nuestro precio lo dice, y el resumen lo cuenta.
      "Sin precio registrado",
      /en 1 tu equipo no registró su precio/,
      // Bajas en tanto por uno → porcentaje.
      "10,0%",
      "15,0%",
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });

  it("con precio pero sin presupuesto comparable no dice que falte el precio", async () => {
    pintar({ batallas: [{ ...GANARON, nuestra_baja: null, baja_ganadora: null }] });
    expect(await screen.findByText("Base sin IVA desconocida")).toBeInTheDocument();
    expect(screen.queryByText(/no registró su precio/)).not.toBeInTheDocument();
  });

  it("sin NIF propio avisa de lo que no se puede afirmar", async () => {
    pintar({ sin_nif_propio: true });
    expect(await screen.findByRole("note")).toHaveTextContent(/no ha declarado su NIF/);
    expect(screen.getByRole("link", { name: /Declararlo en Equipo/ })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#nif",
    );
  });

  it("un cierre perdido adjudicado a nuestro NIF se señala y no cuenta como derrota", async () => {
    pintar({ contradicciones: 1, batallas: [{ ...GANAMOS, resultado: "sin_resolver", contradiccion: true }] });
    expect(await screen.findByRole("note")).toHaveTextContent(/aparece adjudicado al NIF de tu organización/);
    expect(screen.getByText("Cerrado perdido, adjudicado a tu organización")).toBeInTheDocument();
    expect(screen.getByText("Sin resolver")).toBeInTheDocument();
  });

  it("una ficha agrupada manda el grupo y dice que cruza todas sus identidades", async () => {
    pintar({ claves: ["42", "43"] }, [42, 43]);
    expect(await screen.findByText("Cruza las 2 identidades del maestro que suma esta ficha.")).toBeInTheDocument();
    const url = new URL(fetchWithAuth.mock.calls[0][0] as string, "http://x");
    expect(url.pathname).toBe("/api/v1/competitive/empresas/42/contra-mi");
    expect(url.searchParams.get("empresa_ids")).toBe("42,43");
  });

  it("si el backend no declara el grupo, la pestaña no lo afirma", async () => {
    pintar({}, [42, 43]);
    expect(await screen.findByText("Soporte SAP S/4HANA")).toBeInTheDocument();
    expect(screen.queryByText(/identidades del maestro/)).not.toBeInTheDocument();
  });

  it("con una sola identidad no manda grupo", async () => {
    pintar({ claves: ["42"] }, [42]);
    expect(await screen.findByText("Soporte SAP S/4HANA")).toBeInTheDocument();
    expect(fetchWithAuth).toHaveBeenCalledWith(URL_24);
    expect(screen.queryByText(/identidades del maestro/)).not.toBeInTheDocument();
  });

  it("sin cruces lo dice con la ventana, y cambiar la ventana vuelve a pedir", async () => {
    pintar({ n: 0, batallas: [] });
    expect(await screen.findByText(/Ningún expediente en los últimos 24 meses/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "36 meses" }));
    await waitFor(() =>
      expect(fetchWithAuth).toHaveBeenLastCalledWith(
        "/api/v1/competitive/empresas/42/contra-mi?meses=36&organization_id=21",
      ),
    );
  });
});
