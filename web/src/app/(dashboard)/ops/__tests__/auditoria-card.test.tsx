import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen } from "@testing-library/react";
import { AuditoriaCard } from "../_components/administracion/auditoria-card";
import { montarOps, pedidas } from "./montar-ops";

const accion = (id: number, extra: object = {}) => ({
  id,
  ts: "2026-12-01T10:00:00+00:00",
  event_type: "user.admin_changed",
  actor_user_id: 1,
  actor: "Ana",
  outcome: "success",
  resource: "user:7",
  detail: "is_admin=True",
  ...extra,
});
const anonimizada = (extra: object = {}) => accion(2, { actor: null, actor_user_id: 9, ...extra });

const PRIMERA = {
  items: [accion(3), anonimizada({ resource: "user:8", detail: '{"sesiones": 2}' })],
  total: 3,
  offset: 0,
  limit: 10,
};
// La 2 vuelve: alguien hizo algo entre las dos páginas.
const SEGUNDA = { items: [anonimizada(), accion(1, { event_type: "tipo.nuevo" })], total: 4, offset: 2, limit: 10 };

const montar = (verificacion: object = { valid: true, checked: 12000, first_tampered_id: null, error: null }) =>
  montarOps(<AuditoriaCard />, (url) => {
    if (url.includes("/audit/verify")) return verificacion;
    if (url.includes("/admin/users")) return [{ id: 7, email: "luis@tf.es", is_admin: true }];
    return url.includes("offset=2") ? SEGUNDA : PRIMERA;
  });

afterEach(() => vi.unstubAllGlobals());

describe("AuditoriaCard", () => {
  it("dice quién hizo qué y a quién, sin inventar el nombre de una cuenta anonimizada ni enseñar JSON", async () => {
    montar();

    expect(await screen.findByText("Ana")).toBeInTheDocument();
    expect(screen.getByText("Usuario #9")).toBeInTheDocument();
    expect(screen.getAllByText("Cambió el rol de administrador")).toHaveLength(2);
    expect(await screen.findByText("luis@tf.es")).toBeInTheDocument();
    expect(screen.getByText("user:8")).toBeInTheDocument();
    expect(screen.getByText("sesiones: 2")).toBeInTheDocument();
  });

  it("carga la página siguiente sin repetir filas, y un evento sin nombre sale tal cual", async () => {
    montar();

    fireEvent.click(await screen.findByRole("button", { name: "Cargar más" }));
    expect(await screen.findByText("tipo.nuevo")).toBeInTheDocument();
    expect(screen.getAllByText("Usuario #9")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Cargar más" })).not.toBeInTheDocument();
  });

  it("comprueba el registro solo cuando se pide", async () => {
    const fetchMock = montar();
    await screen.findByText("Ana");
    expect(pedidas(fetchMock).some((url) => url.includes("/audit/verify"))).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Comprobar integridad" }));
    expect(await screen.findByText(/El registro está íntegro: 12\.000 eventos/)).toBeInTheDocument();
  });

  const ALTERADO = "El registro no cuadra";
  const SIN_COMPROBAR = "No se pudo comprobar el registro";
  it.each([
    [ALTERADO, SIN_COMPROBAR, { valid: false, checked: 5, first_tampered_id: 4, error: null }],
    [SIN_COMPROBAR, ALTERADO, { valid: null, checked: 0, first_tampered_id: null, error: "Sin cadena" }],
  ])("«%s» no se confunde con «%s»", async (dice, calla, verificacion) => {
    montar(verificacion);
    fireEvent.click(await screen.findByRole("button", { name: "Comprobar integridad" }));
    expect(await screen.findByText(dice)).toBeInTheDocument();
    expect(screen.queryByText(calla)).not.toBeInTheDocument();
  });
});
