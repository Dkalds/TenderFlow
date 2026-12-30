import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";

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

import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { ApiError, apiMutate } from "@/lib/api-client";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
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
  vi.stubGlobal(
    "fetch",
    vi.fn(async (...call: unknown[]) => {
      const url = callUrl(call);
      urlsPedidas.push(url);
      const params = new URLSearchParams(url.split("?")[1]);
      if (url.includes("/grants")) {
        return jsonResponse(concesiones.filter((g) => g.active || params.get("include_inactive") === "true"));
      }
      const estado = params.get("estado");
      return jsonResponse(cola.filter((s) => !estado || s.estado === estado).slice(0, Number(params.get("limit"))));
    }),
  );
  render(<SolicitudesAccesoCard {...opciones} />, { wrapper: conProveedores() });
}

const pulsar = async (name: string) => fireEvent.click(await screen.findByRole("button", { name }));
const dialogo = async () => within(await screen.findByRole("dialog"));

beforeEach(() => {
  urlsPedidas = [];
  mutar.mockReset().mockResolvedValue({ status: "ok", notificado: null });
  vi.mocked(toast.error).mockClear();
});

afterEach(() => vi.unstubAllGlobals());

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

  it("distingue lo que concedió la regla automática de lo que concedió una persona", async () => {
    renderCard([], [{ ...VIVA, granted_by: null, granted_by_name: null, granted_by_rule: "auto:correo_corporativo" }]);

    expect(await screen.findByText(/Concedido por la regla automática el /)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revocar acceso de alguien-1@empresa.es" })).toBeInTheDocument();
  });

  // La solicitud que se reactiva, ya cerrada, solo está en el histórico.
  it.each([
    ["email", "alguien-2@empresa.es", solicitud(2, "atendida")],
    ["domain", "empresa.es", solicitud(9, "descartada")],
  ])("vuelve a conceder un %s (%s) con el PATCH de su solicitud, tras confirmar", async (kind, value, suya) => {
    renderCard([suya], [{ ...REVOCADA, kind, value }]);

    const boton = await screen.findByRole("button", { name: `Volver a conceder acceso a ${value}` });
    await waitFor(() => expect(boton).toBeEnabled());
    fireEvent.click(boton);
    const confirmacion = await dialogo();
    expect(confirmacion.getByText(new RegExp(`${suya.email} recibirá un correo`))).toBeInTheDocument();
    expect(mutar).not.toHaveBeenCalled();

    fireEvent.click(confirmacion.getByRole("button", { name: "Volver a conceder" }));
    await waitFor(() =>
      expect(mutar).toHaveBeenCalledWith(
        "PATCH",
        `${RUTA}/${suya.id}`,
        expect.objectContaining({ estado: "atendida", conceder: kind }),
      ),
    );
  });

  it("sin solicitud que case no deja conceder y lo explica", async () => {
    renderCard([], [REVOCADA]);

    const boton = await screen.findByRole("button", { name: "Volver a conceder acceso a alguien-2@empresa.es" });
    expect(await screen.findByText(/No hay ninguna solicitud con ese correo/)).toBeInTheDocument();
    expect(boton).toBeDisabled();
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
      confirmacion.getByText(/Las cuentas @empresa\.es.*sus claves de API personales dejarán de funcionar/),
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
});
