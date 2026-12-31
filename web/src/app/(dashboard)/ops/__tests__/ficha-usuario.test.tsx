import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { TIPO_REAUTENTICACION } from "@/lib/reautenticacion";
import { respuestaDeContrato } from "@/test/contrato";
import { respuesta } from "@/test/respuesta-api";
import { colgada, escrituras, fallo, montarOps, pedidas } from "./montar-ops";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
const toast = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn() }));
vi.mock("@/lib/toast", () => ({ toast }));

import { FichaUsuario } from "../_components/clientes/ficha-usuario";

const ANA = respuestaDeContrato("/api/v1/admin/users/{user_id}");
const AVISO = respuestaDeContrato("/api/v1/admin/users/{user_id}/aviso");
const RUTA = "/api/v1/admin/users/2";

/** La ficha de Ana vista por el administrador 1. */
function montar({
  persona = ANA,
  aviso = AVISO,
  accion = { status: "ok", action: "x", correo_enviado: null },
}: { persona?: unknown; aviso?: unknown; accion?: unknown } = {}) {
  return montarOps(
    <FichaUsuario userId={2} onClose={() => {}} />,
    (url, metodo) => (metodo === "POST" ? accion : url.startsWith(`${RUTA}/aviso`) ? aviso : persona),
    true,
  );
}

const conFicha = (cambios: Partial<typeof ANA.ficha>) => ({ ...ANA, ficha: { ...ANA.ficha, ...cambios } });

beforeEach(() => vi.clearAllMocks());

describe("FichaUsuario", () => {
  it("dice si puede entrar y por qué, y qué tiene y qué ha recibido", async () => {
    montar();
    const panel = within(await screen.findByRole("dialog", { name: "Ana" }));

    expect(panel.getByText("No puede entrar")).toBeInTheDocument();
    expect(panel.getByText(/no tiene acceso concedido/)).toBeInTheDocument();
    expect(panel.getByText("Sin acceso concedido (con Google)")).toBeInTheDocument();
    expect(panel.getByText("Miembro · sin tecnologías elegidas · con CPV")).toBeInTheDocument();
    expect(panel.getByText("Identificada: 2 · Presentada: 1")).toBeInTheDocument();
    expect(panel.getByText("Resumen diario: 12 expedientes, 3 sin salir")).toBeInTheDocument();
    expect(panel.getByText("Te han asignado una oportunidad")).toBeInTheDocument();
  });

  it("lo que no consta se dice, y no se enseña como un cero ni una raya", async () => {
    montar({
      persona: {
        ...conFicha({
          entrada: { puede_entrar: true, motivos: [] },
          intentos_fallidos: [],
          organizaciones: [],
          oportunidades: {},
          ultimo_aviso_en_campana: null,
          ultimos_correos: [],
          resumenes: [],
        }),
        ultimo_uso: null,
      },
    });
    const panel = within(await screen.findByRole("dialog", { name: "Ana" }));

    expect(panel.getByText("Puede entrar")).toBeInTheDocument();
    expect(panel.getByText("No pertenece a ninguna organización.")).toBeInTheDocument();
    expect(panel.getAllByText("No consta ninguno")).toHaveLength(2);
    expect(panel.getAllByText(/^No consta ningun[oa]\.$/)).toHaveLength(3);
  });

  it("mientras carga lo dice", async () => {
    montar({ persona: colgada() });
    expect(await screen.findByRole("status", { name: "Cargando la ficha" })).toBeInTheDocument();
  });

  it("si la ficha no llega, deja reintentar", async () => {
    let falla = true;
    montarOps(<FichaUsuario userId={2} onClose={() => {}} />, () => (falla ? fallo() : ANA), true);

    const reintentar = await screen.findByRole("button", { name: /Reintentar/ }, { timeout: 5000 });
    falla = false;
    fireEvent.click(reintentar);
    expect(await screen.findByText("No puede entrar")).toBeInTheDocument();
  });
});

describe("por qué no se le avisó", () => {
  async function preguntar(texto: string) {
    fireEvent.change(await screen.findByLabelText("Expediente"), { target: { value: texto } });
    fireEvent.click(screen.getByRole("button", { name: "Ver qué pasó" }));
  }

  it("no pregunta hasta que se pide, y da una frase por regla", async () => {
    const fetchMock = montar();
    await screen.findByLabelText("Expediente");
    expect(pedidas(fetchMock).some((url) => url.includes("/aviso"))).toBe(false);

    await preguntar(" EXP/1 ");

    expect(await screen.findByText("No casa por: CPV: 30000000.")).toBeInTheDocument();
    expect(pedidas(fetchMock)).toContain(`${RUTA}/aviso?expediente=EXP%2F1`);
    expect(screen.getByText("(del equipo)")).toBeInTheDocument();
    expect(screen.getByText(/Lo descartó esa persona o su equipo/)).toHaveTextContent(
      "Ya lo tiene como oportunidad: identificada.",
    );
  });

  it("de la dirección de una ficha saca el identificador", async () => {
    const fetchMock = montar();
    await preguntar("https://app.example/licitaciones/detalle?lic=EXP-1&tab=pliego");

    await screen.findByText("No casa por: CPV: 30000000.");
    expect(pedidas(fetchMock)).toContain(`${RUTA}/aviso?expediente=EXP-1`);
  });

  it.each([
    ["el expediente no existe", { ...AVISO, existe: false }, /No encontramos ese expediente/],
    ["no tiene reglas", { ...AVISO, reglas: [] }, /No tiene ninguna regla que le avise/],
  ])("dice cuando %s", async (_caso, aviso, frase) => {
    montar({ aviso });
    await preguntar("EXP-1");
    expect(await screen.findByText(frase)).toBeInTheDocument();
  });
});

describe("acciones sobre la cuenta", () => {
  it.each([
    ["Mandar enlace de contraseña", "send_password_link"],
    ["Cerrar sus sesiones", "revoke_sessions"],
    ["Quitar el bloqueo", "unlock_login"],
    ["Quitar la verificación en dos pasos", "remove_totp"],
  ])("«%s» se explica y no se ejecuta hasta confirmar", async (rotulo, action) => {
    const fetchMock = montar();
    fireEvent.click(await screen.findByRole("button", { name: rotulo }));
    expect(escrituras(fetchMock)).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: `Sí, ${rotulo.toLowerCase()}` }));
    await waitFor(() => expect(escrituras(fetchMock)).toEqual([["POST", `${RUTA}/deactivate`, { action }]]));
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
  });

  it("si el correo no salió, no lo da por enviado", async () => {
    montar({ accion: { status: "ok", action: "send_password_link", correo_enviado: false } });
    fireEvent.click(await screen.findByRole("button", { name: "Mandar enlace de contraseña" }));
    fireEvent.click(screen.getByRole("button", { name: "Sí, mandar enlace de contraseña" }));

    await waitFor(() => expect(toast.warning).toHaveBeenCalledTimes(1));
    expect(toast.warning.mock.calls[0][0]).toMatch(/no salió/);
    expect(toast.success).not.toHaveBeenCalled();
  });

  it("si pide volver a entrar, ofrece hacerlo en vez de decir que no tiene permiso", async () => {
    montar({ accion: respuesta(403, { type: TIPO_REAUTENTICACION, detail: "Recent authentication required." }) });
    fireEvent.click(await screen.findByRole("button", { name: "Quitar la verificación en dos pasos" }));
    fireEvent.click(screen.getByRole("button", { name: "Sí, quitar la verificación en dos pasos" }));

    expect(await screen.findByRole("button", { name: "Volver a entrar" })).toBeInTheDocument();
  });

  it("solo ofrece lo que tiene sentido para esa cuenta", async () => {
    montar({ persona: conFicha({ verificacion_dos_pasos: false, sesiones_abiertas: 0 }) });
    await screen.findByRole("button", { name: "Quitar el bloqueo" });

    expect(screen.queryByRole("button", { name: "Quitar la verificación en dos pasos" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cerrar sus sesiones" })).not.toBeInTheDocument();
  });

  it.each([
    ["tu propia cuenta", { ...ANA, id: respuestaDeContrato("/api/v1/auth/me").user_id }, /Es tu cuenta/],
    ["una desactivada", { ...ANA, deactivated_at: "2026-09-01T10:00:00+00:00" }, /está desactivada\. Reactívala/],
  ])("no ofrece ninguna sobre %s", async (_caso, persona, frase) => {
    montar({ persona });
    expect(await screen.findByText(frase)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mandar enlace de contraseña" })).not.toBeInTheDocument();
  });
});
