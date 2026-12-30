/**
 * Ops › Accesos y claves › Claves de API de la instancia (CU-20).
 *
 * Los datos van tipados con el esquema generado: si el backend renombra un
 * campo, el test deja de compilar en vez de seguir pasando con una forma vieja.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";
import type { ClaveInstancia, ClavesInstancia } from "../../_hooks/use-admin-api-keys";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { ClavesInstanciaCard } from "../administracion/claves-instancia-card";

const DE_ANA: ClaveInstancia = {
  id: 10,
  name: "Integración CRM",
  prefix: "abcdefgh",
  tier: "free",
  scopes: "data:read",
  user_id: 5,
  owner_email: "ana@empresa.es",
  owner_name: "Ana",
  owner_deactivated: false,
  organization_id: null,
  created_at: "2026-10-01T10:00:00+00:00",
  expires_at: "2026-12-30T10:00:00+00:00",
  last_used: "2026-10-20T08:00:00+00:00",
  estado: "activa",
};

const LEGADA: ClaveInstancia = {
  ...DE_ANA,
  id: 3,
  name: "Script antiguo",
  prefix: null,
  scopes: "*",
  user_id: null,
  owner_email: null,
  owner_name: null,
  expires_at: null,
  last_used: null,
};

const REVOCADA: ClaveInstancia = { ...DE_ANA, id: 11, name: "Vieja de Ana", estado: "revocada" };

const CLAVES: ClavesInstancia = {
  items: [DE_ANA, LEGADA, REVOCADA],
  resumen: { total: 3, activas: 2, activas_sin_dueno: 1, activas_sin_caducidad: 1 },
  truncado: false,
};

/** Monta la tarjeta y devuelve las peticiones que van saliendo, como «MÉTODO ruta». `status` es solo el de la primera. */
function montar(cambios: Partial<ClavesInstancia> = {}, status = 200) {
  const peticiones: string[] = [];
  servir((url, metodo) => {
    peticiones.push(`${metodo} ${url.split("?")[0]}`);
    return metodo === "DELETE"
      ? { id: 3, name: "Script antiguo", user_id: null, estado: "revocada" }
      : respuesta(peticiones.length === 1 ? status : 200, { ...CLAVES, ...cambios });
  });
  render(<ClavesInstanciaCard />, { wrapper: conProveedores() });
  return peticiones;
}

async function fila(nombre: string) {
  return within((await screen.findByText(nombre)).closest("tr")!);
}

describe("Claves de la instancia: listado", () => {
  it("lee la ruta de administración y dice de quién es cada clave, cuándo caduca y si sigue viva", async () => {
    const peticiones = montar();
    const legada = await fila("Script antiguo");
    expect(legada.getByText("Sin dueño")).toBeInTheDocument();
    expect(legada.getByText("Nunca")).toBeInTheDocument();
    expect(legada.getByText("Sin uso registrado")).toBeInTheDocument();
    expect(legada.getByText("todos (*)")).toBeInTheDocument();

    const deAna = await fila("Integración CRM");
    expect(deAna.getByText("ana@empresa.es")).toBeInTheDocument();
    expect(deAna.queryByText("Sin dueño")).toBeNull();

    const revocada = await fila("Vieja de Ana");
    expect(revocada.getByText("Revocada")).toBeInTheDocument();
    expect(revocada.queryByRole("button", { name: /Revocar/ })).toBeNull();

    // Y no las claves propias (`/me/keys`).
    expect(peticiones).toEqual(["GET /api/v1/admin/api-keys"]);
  });

  it("pinta el recuento del servidor, no el de las filas", async () => {
    montar({
      items: [LEGADA],
      resumen: { total: 101, activas: 89, activas_sin_dueno: 89, activas_sin_caducidad: 89 },
      truncado: true,
    });
    await fila("Script antiguo");
    expect(screen.getAllByText("89")).toHaveLength(3);
    expect(screen.getByText("101")).toBeInTheDocument();
    expect(screen.getByText(/Parcial: se enseñan 1 de 101 claves/)).toBeInTheDocument();
  });

  it("dice que no hay claves cuando la instancia no tiene ninguna", async () => {
    montar({ items: [], resumen: { total: 0, activas: 0, activas_sin_dueno: 0, activas_sin_caducidad: 0 } });
    expect(await screen.findByText("No hay ninguna clave de API en la instancia")).toBeInTheDocument();
  });

  it("un fallo se dice, en vez de una lista vacía, y «Reintentar» la trae", async () => {
    const peticiones = montar({}, 500);
    expect(await screen.findByText("No se pudieron cargar las claves")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    await fila("Integración CRM");
    expect(peticiones).toEqual(["GET /api/v1/admin/api-keys", "GET /api/v1/admin/api-keys"]);
    expect(screen.queryByText("No se pudieron cargar las claves")).toBeNull();
  });
});

describe("Claves de la instancia: revocar", () => {
  it("pide confirmación, cancelar no revoca, y tras revocar se vuelve a pedir la lista", async () => {
    const peticiones = montar();
    const legada = await fila("Script antiguo");
    const revocar = () => legada.getByRole("button", { name: "Revocar la clave Script antiguo" });

    fireEvent.click(revocar());
    fireEvent.click(legada.getByRole("button", { name: "Cancelar" }));
    fireEvent.click(revocar());
    expect(peticiones).toHaveLength(1);

    fireEvent.click(legada.getByRole("button", { name: "Confirmar: revocar la clave Script antiguo" }));
    await waitFor(() =>
      expect(peticiones.slice(1)).toEqual(["DELETE /api/v1/admin/api-keys/3", "GET /api/v1/admin/api-keys"]),
    );
  });
});
