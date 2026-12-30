/** La tarjeta que enciende el informe semanal: qué se guarda, en qué horario y quién la ve. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { toastSuccess, toastError, fetchWithAuth, apiMutate } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  fetchWithAuth: vi.fn(),
  apiMutate: vi.fn(),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: toastError } }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
  apiMutate,
}));

import { InformeSemanalCard, proximaEntrega } from "@/app/(dashboard)/equipo/_components/informe-semanal-card";
import { DIAS } from "@/hooks/use-report-schedule";
import { aHorarioLocal, aHorarioUtc } from "@/app/(dashboard)/equipo/_lib/horario-informe";
import { conProveedores } from "@/test/proveedores";

const PROGRAMACION = {
  organization_id: 7,
  tipo: "pipeline_semanal",
  activo: false,
  dia_semana: 0,
  hora_utc: 7,
  destinatarios: null,
  ultimo_envio_at: null,
  ultimo_estado: null,
};

function renderCard(cambios: Record<string, unknown> = {}, canManage = true) {
  fetchWithAuth.mockResolvedValue({ ...PROGRAMACION, ...cambios });
  apiMutate.mockResolvedValue({ ...PROGRAMACION, activo: true });
  return render(<InformeSemanalCard organizationId={7} canManage={canManage} />, { wrapper: conProveedores() });
}

/** El `<span>` visible del trigger; Radix pinta además un `<option>` oculto. */
const trigger = (texto: string) => screen.getByText(texto, { selector: "span" });
const guardar = () => screen.getByRole("button", { name: /Guardar programación/ });

// En UTC a propósito: el resultado no puede depender de la zona del runner.
it.each([
  ["el jueves siguiente", 3, "2026-09-17T07:00:00.000Z"],
  ["la semana siguiente si la hora de hoy ya pasó", 1, "2026-09-22T07:00:00.000Z"],
  ["el lunes, que es el 0 (no el domingo)", 0, "2026-09-21T07:00:00.000Z"],
])("proximaEntrega desde un martes a las 10: %s", (_caso, dia, entrega) => {
  expect(proximaEntrega(dia, 7, new Date("2026-09-15T10:00:00Z")).toISOString()).toBe(entrega);
});

const VERANO = "2026-09-15T10:00:00Z";
const INVIERNO = "2026-01-20T10:00:00Z";

// Con la zona fijada: en un runner en UTC, no convertir daría el mismo resultado.
describe("el horario en Madrid", () => {
  const zona = process.env.TZ;
  beforeEach(() => {
    process.env.TZ = "Europe/Madrid";
  });
  afterEach(() => {
    if (zona === undefined) delete process.env.TZ;
    else process.env.TZ = zona;
  });

  it.each([
    ["el lunes a la 1 en verano es el domingo a las 23 UTC", VERANO, 0, 1, 6, 23],
    ["el lunes a las 9 en invierno es el lunes a las 8 UTC", INVIERNO, 0, 9, 0, 8],
  ])("%s, y al revés", (_caso, iso, dia, hora, dia_semana, hora_utc) => {
    const desde = new Date(iso);
    expect(aHorarioUtc(dia, hora, desde)).toEqual({ dia_semana, hora_utc });
    expect(aHorarioLocal(dia_semana, hora_utc, desde)).toEqual({ dia, hora });
  });
});

// Vale en cualquier zona de desfase entero.
it.each([VERANO, INVIERNO])("el horario va y vuelve entre local y UTC sin moverse (%s)", (iso) => {
  const desde = new Date(iso);
  for (let dia = 0; dia < 7; dia += 1) {
    for (let hora = 0; hora < 24; hora += 1) {
      const utc = aHorarioUtc(dia, hora, desde);
      expect(aHorarioLocal(utc.dia_semana, utc.hora_utc, desde)).toEqual({ dia, hora });
      const local = aHorarioLocal(dia, hora, desde);
      expect(aHorarioUtc(local.dia, local.hora, desde)).toEqual({ dia_semana: dia, hora_utc: hora });
    }
  }
});

describe("InformeSemanalCard", () => {
  it("enseña lo guardado, no deja guardar sin cambios y sin destinatarios manda null", async () => {
    renderCard();

    const interruptor = await screen.findByRole("switch");
    // Lunes a las 07:00 UTC, enseñado en el horario de quien mira.
    const local = aHorarioLocal(PROGRAMACION.dia_semana, PROGRAMACION.hora_utc);
    expect(trigger(DIAS[local.dia])).toBeInTheDocument();
    expect(trigger(`${String(local.hora).padStart(2, "0")}:00`)).toBeInTheDocument();
    expect(guardar()).toBeDisabled();

    fireEvent.click(interruptor);
    await waitFor(() => expect(guardar()).not.toBeDisabled());
    fireEvent.click(guardar());

    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(1));
    // `null` es «owner y admin»; una lista vacía sería «a nadie».
    expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/7/report-schedule", {
      activo: true,
      dia_semana: 0,
      hora_utc: 7,
      destinatarios: null,
    });
    await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
  });

  it("para un correo mal escrito nombrándolo; la lista buena la parte por líneas", async () => {
    renderCard();

    const caja = await screen.findByLabelText("Destinatarios");
    fireEvent.change(caja, { target: { value: "direccion@example.test\nno-es-un-correo" } });
    fireEvent.click(guardar());
    await waitFor(() => expect(toastError).toHaveBeenCalled());
    expect(String(toastError.mock.calls[0][0])).toContain("no-es-un-correo");
    expect(apiMutate).not.toHaveBeenCalled();

    fireEvent.change(caja, { target: { value: "direccion@example.test\n  comite@example.test  \n\n" } });
    fireEvent.click(guardar());
    await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(1));
    expect(apiMutate.mock.calls[0][2]).toMatchObject({
      destinatarios: ["direccion@example.test", "comite@example.test"],
    });
  });

  it("explica el último envío en vez de enseñar el código crudo", async () => {
    renderCard({ activo: true, ultimo_envio_at: "2026-09-14T07:12:00Z", ultimo_estado: "enviado:2/3" });

    expect(await screen.findByText(/Enviado a 2 de 3/)).toBeInTheDocument();
  });

  it("no se pinta ni pide nada para quien no es owner ni admin", async () => {
    const { container } = renderCard({}, false);

    await waitFor(() => expect(container).toBeEmptyDOMElement());
    expect(fetchWithAuth).not.toHaveBeenCalled();
  });
});
