import { describe, it, expect, vi, beforeEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor, within } from "@testing-library/react";

/**
 * Ninguna solicitud pendiente puede caerse de la pantalla: el endpoint devuelve
 * las N más recientes, así que el filtro por estado tiene que viajar en la
 * query. Por eso se mira la URL que sale: filtrar en cliente pintaría lo mismo
 * y volvería a perder filas.
 */

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  apiMutate: vi.fn(),
}));

import { ApiError, apiMutate } from "@/lib/api-client";
import { TIPO_REAUTENTICACION } from "@/lib/reautenticacion";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";
import type { OpcionesSolicitudesAcceso } from "../../_hooks/use-solicitudes-acceso";
import { SolicitudesAccesoCard } from "../solicitudes-acceso-card";

const mutar = vi.mocked(apiMutate);

const RUTA = "/api/v1/admin/solicitudes-acceso";
// 500 es el `le=500` del endpoint: sin `limit` cortaría en 100 y por encima responde 422.
const PENDIENTES = `${RUTA}?estado=pendiente&limit=500`;
const HISTORICO = `${RUTA}?limit=500`;

const solicitud = (id: number, estado: string) => ({
  id,
  email: `alguien-${id}@empresa.es`,
  estado,
  created_at: "2026-08-01T00:00:00Z",
});

const VIVA = {
  id: 1,
  kind: "email",
  value: "alguien-1@empresa.es",
  active: true,
  granted_by: 7 as number | null,
  granted_by_name: "Admin Uno" as string | null,
  created_at: "2026-08-01T10:00:00Z",
  updated_at: "2026-08-02T10:00:00Z",
  revoked_at: null as string | null,
};
const REVOCADA = {
  ...VIVA,
  id: 2,
  value: "alguien-2@empresa.es",
  active: false,
  granted_by: null,
  granted_by_name: null,
  revoked_at: "2026-07-05T10:00:00Z",
};

let urlsPedidas: string[] = [];

/**
 * Monta la tarjeta sobre un backend de mentira que filtra y recorta como el
 * real. `cola` va en el orden de la respuesta: lo más reciente primero.
 */
function renderCard(
  cola: ReturnType<typeof solicitud>[],
  concesiones: (typeof VIVA & { granted_by_rule?: string })[] = [],
  opciones: OpcionesSolicitudesAcceso = {},
) {
  servir((url) => {
    urlsPedidas.push(url);
    const params = new URLSearchParams(url.split("?")[1]);
    if (url.includes("/grants")) {
      return concesiones.filter((g) => g.active || params.get("include_inactive") === "true");
    }
    const estado = params.get("estado");
    return cola.filter((s) => !estado || s.estado === estado).slice(0, Number(params.get("limit")));
  });
  render(<SolicitudesAccesoCard {...opciones} />, { wrapper: conProveedores() });
}

const pulsar = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));
const dialogo = async () => within(await screen.findByRole("dialog"));

beforeEach(() => {
  urlsPedidas = [];
  mutar.mockReset().mockResolvedValue({ status: "ok", notificado: null });
});

describe("SolicitudesAccesoCard", () => {
  it("pide las pendientes al servidor, y el histórico solo si se abre", async () => {
    renderCard([solicitud(1, "pendiente"), solicitud(2, "descartada")]);

    expect(await screen.findByText("alguien-1@empresa.es")).toBeInTheDocument();
    expect(screen.queryByText("alguien-2@empresa.es")).not.toBeInTheDocument();
    expect(urlsPedidas).toContain(PENDIENTES);
    expect(urlsPedidas).not.toContain(HISTORICO);

    await pulsar("Todas");
    expect(await screen.findByText("alguien-2@empresa.es")).toBeInTheDocument();
    expect(urlsPedidas).toContain(HISTORICO);
  });

  it("el contador no se calcula sobre la ventana que se está mirando", async () => {
    renderCard([solicitud(1, "pendiente"), solicitud(2, "pendiente"), solicitud(3, "atendida")]);
    expect(await screen.findByText("2 pendientes")).toBeInTheDocument();

    await pulsar("Todas");
    await screen.findByText("alguien-3@empresa.es");
    expect(screen.getByText("2 pendientes")).toBeInTheDocument();
  });

  it("cuando la respuesta llega al tope lo dice, en vez de dar un número redondo", async () => {
    // Con un tope de 3: el de verdad obligaría a pintar 500 filas en jsdom.
    renderCard(
      [1, 2, 3, 4, 5].map((id) => solicitud(id, "pendiente")),
      [],
      { limite: 3 },
    );

    expect(await screen.findByText("3+ pendientes")).toBeInTheDocument();
    expect(screen.getByText(/Se muestran las 3 más recientes/)).toBeInTheDocument();
  });

  it("sin pendientes no dice «no ha llegado ninguna solicitud»", async () => {
    renderCard([solicitud(2, "atendida")]);

    expect(await screen.findByText(/No queda ninguna solicitud pendiente/)).toBeInTheDocument();
  });

  it("conceder una solicitud activa el email, avisa y refresca las listas", async () => {
    renderCard([solicitud(1, "pendiente")]);
    await screen.findByText("alguien-1@empresa.es");
    const pedidasAntes = urlsPedidas.length;

    await pulsar("Conceder email y avisar");

    await waitFor(() => expect(urlsPedidas.length).toBeGreaterThan(pedidasAntes));
    expect(mutar).toHaveBeenCalledWith("PATCH", `${RUTA}/1`, {
      estado: "atendida",
      conceder: "email",
      notificar: true,
    });
  });
});

describe("accesos concedidos", () => {
  it("lista vivos y revocados con quién concedió cada uno, y solo los vivos se revocan", async () => {
    renderCard([], [VIVA, REVOCADA]);

    expect(await screen.findByText(/Concedido por Admin Uno el /)).toBeInTheDocument();
    // Sin autor registrado no se inventa uno.
    expect(screen.getByText(/Concedido por autor no registrado · revocado el /)).toBeInTheDocument();
    expect(screen.getByText("Accesos revocados")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revocar acceso de alguien-1@empresa.es" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Revocar acceso de alguien-2@empresa.es" })).toBeNull();
  });

  it.each([
    ["auto:correo_corporativo", /Concedido por la regla automática el /],
    ["auto:invitacion", /Concedido por la invitación de un equipo el /],
  ])("distingue lo que concedió %s de lo que concedió una persona", async (granted_by_rule, texto) => {
    renderCard([], [{ ...VIVA, granted_by: null, granted_by_name: null, granted_by_rule }]);

    expect(await screen.findByText(texto)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revocar acceso de alguien-1@empresa.es" })).toBeInTheDocument();
  });

  it.each([
    ["email", "alguien-2@empresa.es", /recibirá un correo avisándole/],
    ["domain", "empresa.es", /No se avisa a nadie por correo/],
  ])("vuelve a conceder un %s (%s) tras confirmar, sin necesitar su solicitud", async (kind, value, aviso) => {
    renderCard([], [{ ...REVOCADA, kind, value }]);

    await pulsar(`Volver a conceder acceso a ${value}`);
    const confirmacion = await dialogo();
    expect(confirmacion.getByText(aviso)).toBeInTheDocument();
    expect(mutar).not.toHaveBeenCalled();

    fireEvent.click(confirmacion.getByRole("button", { name: "Volver a conceder" }));
    // Sin decirlo a propósito, la API no devuelve un acceso que se retiró.
    await waitFor(() =>
      expect(mutar).toHaveBeenCalledWith("POST", `${RUTA}/grants`, { kind, value, volver_a_conceder: true }),
    );
  });

  it.each([
    [true, "success", "Aviso reenviado"],
    [false, "warning", "El correo no salió"],
  ] as const)(
    "reenvía el aviso tras confirmar en la fila; con notificado=%s lo dice",
    async (notificado, tono, texto) => {
      mutar.mockResolvedValue({ status: "ok", notificado });
      renderCard([], [VIVA, { ...VIVA, id: 3, kind: "domain", value: "empresa.es" }]);

      await pulsar("Reenviar aviso a alguien-1@empresa.es");
      // A un dominio no hay a quién escribir.
      expect(screen.queryByRole("button", { name: "Reenviar aviso a empresa.es" })).toBeNull();
      expect(mutar).not.toHaveBeenCalled();

      await pulsar("Sí, reenviar");
      await waitFor(() => expect(mutar).toHaveBeenCalledWith("POST", `${RUTA}/grants/1/aviso`));
      await waitFor(() => expect(vi.mocked(toast[tono]).mock.calls.at(-1)?.[0]).toBe(texto));
    },
  );
});

describe("dar acceso sin solicitud", () => {
  const escribir = async (etiqueta: string, value: string) =>
    fireEvent.change(await screen.findByLabelText(etiqueta), { target: { value } });

  it.each([
    [true, "success", "Acceso dado y aviso enviado"],
    [false, "warning", "Acceso dado; el correo no salió"],
  ] as const)("a un correo, tras confirmar; con notificado=%s lo dice", async (notificado, tono, texto) => {
    mutar.mockResolvedValue({ status: "ok", notificado });
    renderCard([]);

    await escribir("Correo de la persona", " ana@empresa.es ");
    await pulsar("Dar acceso");
    expect(await screen.findByText("ana@empresa.es podrá entrar y recibirá un correo que se lo dice.")).toBeVisible();
    // Está dentro del formulario: un segundo Enter no puede confirmar por su cuenta.
    expect(screen.getByRole("button", { name: "Cancelar" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Sí, dar acceso" })).toHaveAttribute("type", "button");
    expect(mutar).not.toHaveBeenCalled();

    await pulsar("Sí, dar acceso");
    await waitFor(() =>
      expect(mutar).toHaveBeenCalledWith("POST", `${RUTA}/grants`, { kind: "email", value: "ana@empresa.es" }),
    );
    await waitFor(() => expect(vi.mocked(toast[tono]).mock.calls.at(-1)?.[0]).toBe(texto));
    await waitFor(() => expect(screen.getByLabelText("Correo de la persona")).toHaveValue(""));
  });

  it("a un dominio dice que entra cualquiera y que no se avisa a nadie", async () => {
    renderCard([]);

    await pulsar("Dominio");
    await escribir("Dominio de la empresa", "@empresa.es");
    await pulsar("Dar acceso");
    expect(await screen.findByText(/Cualquier cuenta @empresa\.es podrá entrar/)).toBeInTheDocument();

    // Cambiar lo escrito después de pedirlo desarma la confirmación.
    await escribir("Dominio de la empresa", "otra.es");
    expect(screen.queryByRole("button", { name: "Sí, dar acceso" })).toBeNull();
    expect(mutar).not.toHaveBeenCalled();
  });

  it.each([
    ["Correo", "Correo de la persona", "ana-sin-arroba", "Ese correo no parece válido."],
    ["Dominio", "Dominio de la empresa", "https://empresa.es", "Escribe un dominio, como empresa.com."],
  ])("un %s mal escrito se explica en el campo y no se manda", async (tipo, etiqueta, value, error) => {
    renderCard([]);

    await pulsar(tipo);
    await escribir(etiqueta, value);
    await pulsar("Dar acceso");

    expect(await screen.findByText(error)).toBeInTheDocument();
    expect(screen.getByLabelText(etiqueta)).toHaveAttribute("aria-invalid", "true");
    expect(screen.queryByRole("button", { name: "Sí, dar acceso" })).toBeNull();
  });
});

describe("invitados que no pueden entrar en su equipo", () => {
  const INVITADO = {
    id: 5,
    email: "bea@empresa.es",
    organization_id: 21,
    organization_name: "Cliente SL",
    invited_by_name: "Ana",
    created_at: "2026-08-01T10:00:00Z",
    expires_at: "2026-08-08T10:00:00Z",
    caducada: false,
    tiene_acceso: false,
  };
  const TITULO = "Invitados que no pueden entrar en su equipo";
  const EXPLICACION = /Con un correo de empresa, el acceso se da solo al invitar/;

  /** La tarjeta con la cola y las concesiones vacías: solo cambia quién está invitado. */
  function conInvitados(contestar: () => unknown) {
    servir((url) => (url === `${RUTA}/invitados` ? contestar() : []));
    render(<SolicitudesAccesoCard />, { wrapper: conProveedores() });
  }

  it("dice quién lo invitó y desde dónde, y dar acceso se confirma en su fila", async () => {
    conInvitados(() => [INVITADO]);

    expect(await screen.findByText(TITULO)).toBeInTheDocument();
    expect(screen.getByText(/Cliente SL · invitado por Ana el .* · caduca el /)).toBeInTheDocument();
    expect(screen.getByText(EXPLICACION)).toBeInTheDocument();
    await pulsar("Dar acceso a bea@empresa.es");
    expect(mutar).not.toHaveBeenCalled();

    await pulsar("Sí, dar acceso");
    await waitFor(() =>
      expect(mutar).toHaveBeenCalledWith("POST", `${RUTA}/grants`, { kind: "email", value: "bea@empresa.es" }),
    );
  });

  it("de una invitación caducada con acceso dice qué falta y no ofrece dárselo", async () => {
    conInvitados(() => [{ ...INVITADO, caducada: true, tiene_acceso: true }]);

    expect(await screen.findByText(/solo falta que su equipo le reenvíe la invitación/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dar acceso a bea@empresa.es" })).toBeNull();
    // A nadie de la lista le falta el acceso: no se explica cómo dárselo.
    expect(screen.getByText(TITULO)).toBeInTheDocument();
    expect(screen.queryByText(EXPLICACION)).toBeNull();
  });

  it("a quien se le retiró el acceso lo dice antes de pulsar, y devolvérselo va a propósito", async () => {
    conInvitados(() => [{ ...INVITADO, decision_previa: "acceso_retirado" }]);

    expect(await screen.findByText("Ya tuvo acceso y se le retiró.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Dar acceso a bea@empresa.es" })).toBeNull();
    await pulsar("Volver a conceder acceso a bea@empresa.es");
    expect(screen.getByText(/bea@empresa\.es podrá entrar otra vez/)).toBeInTheDocument();
    expect(mutar).not.toHaveBeenCalled();

    await pulsar("Sí, volver a conceder");
    await waitFor(() =>
      expect(mutar).toHaveBeenCalledWith("POST", `${RUTA}/grants`, {
        kind: "email",
        value: "bea@empresa.es",
        volver_a_conceder: true,
      }),
    );
  });

  it("con la cuenta desactivada dice que antes hay que reactivarla y no ofrece dar acceso", async () => {
    conInvitados(() => [{ ...INVITADO, decision_previa: "cuenta_desactivada" }]);

    expect(await screen.findByText(/Su cuenta está desactivada: reactívala antes/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /acceso a bea@empresa\.es/ })).toBeNull();
  });

  it("sin ninguno no ocupa sitio, y si no se pudo saber lo dice", async () => {
    conInvitados(() => []);
    expect(await screen.findByText(/No hay concesiones dinámicas/)).toBeInTheDocument();
    expect(screen.queryByText(TITULO)).toBeNull();
    cleanup();

    conInvitados(() => respuesta(500, { detail: "caída" }));
    expect(await screen.findByText("No se pudo saber si hay invitados sin acceso")).toBeInTheDocument();
  });
});

describe("confirmaciones", () => {
  it("«Conceder dominio» dice qué abre y a quién avisa, y no escribe hasta confirmar", async () => {
    renderCard([solicitud(1, "pendiente")]);

    await pulsar("Conceder dominio");
    fireEvent.click((await dialogo()).getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(mutar).not.toHaveBeenCalled();

    await pulsar("Conceder dominio");
    const confirmacion = await dialogo();
    expect(confirmacion.getByText(/Cualquier cuenta @empresa\.es podrá iniciar sesión/)).toBeInTheDocument();
    expect(confirmacion.getByText(/Se avisará por correo a alguien-1@empresa\.es/)).toBeInTheDocument();
    expect(mutar).not.toHaveBeenCalled();

    fireEvent.click(confirmacion.getByRole("button", { name: "Conceder dominio" }));
    await waitFor(() =>
      expect(mutar).toHaveBeenCalledWith("PATCH", `${RUTA}/1`, {
        estado: "atendida",
        conceder: "domain",
        notificar: true,
      }),
    );
  });

  it("«Revocar» nombra a quién afecta y solo revoca al confirmar", async () => {
    renderCard([], [{ ...VIVA, kind: "domain", value: "empresa.es" }]);

    await pulsar("Revocar acceso de empresa.es");
    const confirmacion = await dialogo();
    expect(confirmacion.getByText("Revocar el acceso de empresa.es")).toBeInTheDocument();
    expect(
      confirmacion.getByText(
        /las cuentas @empresa\.es.*se les cierra la sesión.*sus claves de API personales dejarán de funcionar/,
      ),
    ).toBeInTheDocument();
    expect(mutar).not.toHaveBeenCalled();

    fireEvent.click(confirmacion.getByRole("button", { name: "Revocar" }));
    await waitFor(() => expect(mutar).toHaveBeenCalledWith("DELETE", `${RUTA}/grants/1`));
  });

  it("el 422 de un dominio no concedible sale en un solo aviso, con su motivo", async () => {
    const motivo = "El dominio gmail.com es de un proveedor de correo público.";
    mutar.mockRejectedValue(new ApiError(422, motivo));
    renderCard([solicitud(1, "pendiente")]);

    await pulsar("Conceder dominio");
    fireEvent.click((await dialogo()).getByRole("button", { name: "Conceder dominio" }));

    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.error).toHaveBeenCalledWith(
      "No se pudo actualizar la solicitud",
      expect.objectContaining({ description: motivo }),
    );
  });

  it.each([
    ["No se pudo actualizar la solicitud", "Conceder dominio", [solicitud(1, "pendiente")], []],
    ["No se pudo dar el acceso", "Volver a conceder", [], [REVOCADA]],
  ])("con la sesión antigua, «%s» ofrece volver a entrar", async (titulo, boton, cola, concesiones) => {
    mutar.mockRejectedValue(new ApiError(403, "Reauthenticate…", TIPO_REAUTENTICACION));
    renderCard(cola, concesiones);

    fireEvent.click((await screen.findAllByRole("button", { name: new RegExp(`^${boton}`) }))[0]);
    fireEvent.click((await dialogo()).getByRole("button", { name: boton }));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        titulo,
        expect.objectContaining({ action: expect.objectContaining({ label: "Volver a entrar" }) }),
      ),
    );
  });
});
