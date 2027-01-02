/** CU-57: qué recurso cabe al perder, hasta cuándo, y lo único que pone la empresa. */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { RecursoAdjudicacion } from "@/components/pursuits/recurso-adjudicacion";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/utils")>()),
  diaISO: () => "2027-01-15",
}));
vi.mock("@/components/pursuits/kit-documento", () => ({
  KitDocumento: ({ plantilla, pursuitId }: { plantilla: string; pursuitId: number }) => (
    <p>
      Word {plantilla} de {pursuitId}
    </p>
  ),
}));
const rol = vi.hoisted(() => ({ escribe: true }));
vi.mock("@/hooks/use-organization", () => ({ usePuedeEscribir: () => rol.escribe }));
const mutateAsync = vi.fn().mockResolvedValue({});
vi.mock("@/hooks/use-pursuits", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-pursuits")>()),
  useUpdatePursuit: () => ({ mutateAsync, isPending: false }),
}));

const ESTIMADO: Schemas["RecursoAdjudicacion"] = {
  clase: "especial",
  nombre: "Recurso especial en materia de contratación",
  explicacion: "Cabe porque el valor estimado pasa de 100.000 €.",
  base_legal: "Arts. 44 y 50.1.d LCSP.",
  acceso: "Puedes pedir ver el expediente dentro del plazo.",
  plazo: "15 días hábiles",
  vence: "2027-01-29",
  desde: "2027-01-07",
  estimado: true,
  vencido: false,
  fecha_adjudicacion: "2027-01-07",
  notificada_el: null,
  descartado: false,
};

const montar = (cambios: Partial<typeof ESTIMADO> = {}) =>
  render(
    <RecursoAdjudicacion
      pursuit={{ id: 9, licitacion_id: "EXP-9" } as Pursuit}
      recurso={{ ...ESTIMADO, ...cambios }}
    />,
  );
const fecha = () => screen.getByLabelText("Te la notificaron el");
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  rol.escribe = true;
  mutateAsync.mockClear();
});

describe("RecursoAdjudicacion", () => {
  it("sin la fecha de la notificación dice que es una estimación y cómo dejar de serlo", () => {
    const { container } = montar();
    expect(container).toHaveTextContent(
      "Fecha estimada: 29 ene 2027, 15 días hábiles desde la adjudicación publicada.",
    );
    expect(container).toHaveTextContent("pon la fecha para saber el día");
    expect(screen.getByText("Word acceso_expediente de 9")).toBeInTheDocument();
    expect(screen.getByText(/No es asesoramiento jurídico/)).toBeInTheDocument();
  });

  it("guarda la fecha de la notificación, y no una futura", () => {
    montar();
    expect(screen.getByRole("button", { name: "Guardar fecha" })).toBeDisabled();
    fireEvent.change(fecha(), { target: { value: "2027-01-16" } });
    expect(screen.getByText("No puede ser una fecha futura.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Guardar fecha" })).toBeDisabled();

    fireEvent.change(fecha(), { target: { value: "2027-01-11" } });
    pulsar("Guardar fecha");
    expect(mutateAsync).toHaveBeenCalledExactlyOnceWith({
      recurso: { notificada_el: "2027-01-11", descartado: false },
    });
  });

  it("descartarlo y volver atrás conservan la fecha puesta", () => {
    const { rerender } = montar({ notificada_el: "2027-01-11", estimado: false, vence: "2027-02-01" });
    expect(screen.getByText(/Tienes hasta el/)).toHaveTextContent("Tienes hasta el 1 feb 2027");
    pulsar("No vamos a recurrir");
    expect(mutateAsync).toHaveBeenLastCalledWith({ recurso: { notificada_el: "2027-01-11", descartado: true } });

    rerender(
      <RecursoAdjudicacion
        pursuit={{ id: 9, licitacion_id: "EXP-9" } as Pursuit}
        recurso={{ ...ESTIMADO, notificada_el: "2027-01-11", descartado: true }}
      />,
    );
    expect(screen.getByText(/Habéis decidido no recurrir/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Te la notificaron el")).not.toBeInTheDocument();
    pulsar("Volver a valorarlo");
    expect(mutateAsync).toHaveBeenLastCalledWith({ recurso: { notificada_el: "2027-01-11", descartado: false } });
  });

  it.each([
    [{ vencido: true, vence: "2027-01-08" }, "Contando desde la adjudicación publicada, el plazo acabó el 8 ene 2027."],
    [{ vencido: true, vence: "2027-01-08", estimado: false }, "El plazo para recurrir acabó el 8 ene 2027."],
    [{ vence: null, estimado: false }, "Tienes 15 días hábiles desde que te notificaron la adjudicación."],
  ])("dice cómo está el plazo: caso %#", (cambios, frase) => {
    expect(montar(cambios).container).toHaveTextContent(frase);
  });

  it("sin plazo que calcular (Navarra) no da fecha ni la pide", () => {
    const { container } = montar({ clase: "foral", plazo: null, vence: null });
    expect(container).not.toHaveTextContent(/hasta el|Fecha estimada/);
    expect(screen.queryByLabelText("Te la notificaron el")).not.toBeInTheDocument();
  });

  it("con el rol de solo lectura se lee, no se anota", () => {
    rol.escribe = false;
    montar();
    expect(screen.getByText(ESTIMADO.explicacion)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
