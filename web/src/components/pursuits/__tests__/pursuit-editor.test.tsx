import type { ComponentProps } from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { PursuitEditor } from "@/components/pursuits/pursuit-editor";
import type { Pursuit } from "@/hooks/use-pursuits";
import { respuestaDeContrato } from "@/test/contrato";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const mutateAsync = vi.fn().mockResolvedValue({});
const miembros = { data: [] as Array<{ user_id: number; display_name: string | null; email: string | null }> };
vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useUpdatePursuit: () => ({ mutateAsync, isPending: false }),
}));
vi.mock("@/hooks/use-organization", () => ({ useOrganizationMembers: () => miembros }));

const BASE = respuestaDeContrato("/api/v1/pursuits/{pursuit_id}");
const GANADA: Partial<Pursuit> = { status: "won", decision: "go", decision_reason: "Encaja", outcome: "won" };

const montar = (cambios: Partial<Pursuit> = {}, decisiones?: ComponentProps<typeof PursuitEditor>["decisiones"]) =>
  render(<PursuitEditor pursuit={{ ...BASE, ...cambios }} decisiones={decisiones} />);
const guardar = () => screen.getByRole("button", { name: /Guardar cambios/ });
const ofertar = () =>
  fireEvent.change(screen.getByLabelText("Oferta prevista, sin IVA (€)"), { target: { value: "90000" } });

beforeEach(() => {
  mutateAsync.mockClear();
  miembros.data = [
    { user_id: 5, display_name: "Ana Gómez", email: "ana@example.test" },
    { user_id: 9, display_name: null, email: "solo-correo@example.test" },
    { user_id: 11, display_name: null, email: null },
  ];
});

describe("PursuitEditor responsible-person selector", () => {
  it.each([
    [null, "Sin asignar"],
    [5, "Ana Gómez"],
    [9, "solo-correo@example.test"],
    [11, "Usuario 11"],
  ])("con responsable %s enseña «%s», nunca el id a secas", (responsible_user_id, nombre) => {
    montar({ responsible_user_id });
    // El `<span>` visible del trigger: Radix monta además un `<select>` nativo con las mismas opciones.
    expect(screen.getByText(nombre, { selector: "span" })).toBeInTheDocument();
    expect(screen.queryByText(String(responsible_user_id), { selector: "span" })).not.toBeInTheDocument();
  });

  it("submits the numeric responsible_user_id already set on the pursuit", async () => {
    montar({ responsible_user_id: 5 });
    ofertar();
    fireEvent.click(guardar());
    await vi.waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith(expect.objectContaining({ responsible_user_id: 5 })),
    );
  });
});

describe("PursuitEditor — solo lo que la fase admite", () => {
  it("guardar solo se activa con cambios", () => {
    montar();
    expect(guardar()).toBeDisabled();
    expect(screen.getByText("Sin cambios que guardar.")).toBeInTheDocument();
    ofertar();
    expect(guardar()).toBeEnabled();
  });

  it("abierta, no ofrece campos de cierre ni un NO-GO que el backend rechaza, y dice dónde se cambia la fase", () => {
    montar({}, ["pending", "go"]);
    expect(screen.queryByLabelText("Importe adjudicado (€)")).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/Nota de cierre/)).not.toBeInTheDocument();
    expect(screen.queryByText("NO-GO", { selector: "option" })).not.toBeInTheDocument();
    expect(screen.getByText("GO", { selector: "option" })).toBeInTheDocument();
    expect(screen.getByText("El NO-GO se toma en la fase «Decisión».")).toBeInTheDocument();
    expect(screen.getByText(/La fase se cambia desde «Para salir de…», arriba/)).toBeInTheDocument();
  });

  it("con la oferta en marcha la decisión es GO y no se puede cambiar", () => {
    montar({ status: "preparing", decision: "go", decision_reason: "Encaja" }, ["go"]);
    expect(screen.getByRole("combobox", { name: /Decisión/ })).toBeDisabled();
    expect(screen.getByText(/la decisión es GO\. Para abandonarla, retírala\./)).toBeInTheDocument();
  });

  it("cerrada, deja corregir cuándo se resolvió y manda solo esa fecha", async () => {
    montar({ ...GANADA, submitted_at: "2026-05-04T10:00:00Z", closed_at: "2026-07-30T10:00:00Z" }, ["go"]);
    const cierre = screen.getByLabelText("Resuelta el");
    expect(cierre).toHaveValue("2026-07-30");

    fireEvent.change(cierre, { target: { value: "2026-04-01" } });
    expect(screen.getByRole("alert")).toHaveTextContent(/antes de presentarla/);

    fireEvent.change(cierre, { target: { value: "2026-06-15" } });
    fireEvent.click(guardar());
    await vi.waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith(expect.objectContaining({ fecha_cierre: "2026-06-15" })),
    );
    expect(mutateAsync.mock.calls[0][0]).not.toHaveProperty("fecha_presentacion");
  });

  it("cerrada, enseña el resultado fijo y deja completar el cierre", () => {
    montar(GANADA, ["go"]);
    expect(screen.getByText("Ganada")).toBeInTheDocument();
    expect(screen.getByText("Una oportunidad cerrada ya no cambia de resultado.")).toBeInTheDocument();
    expect(screen.getByLabelText("Importe adjudicado (€)")).toBeInTheDocument();
    expect(screen.getByLabelText("Nota de cierre")).toBeInTheDocument();
  });
});
