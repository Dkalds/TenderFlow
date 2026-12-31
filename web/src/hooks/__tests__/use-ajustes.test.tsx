/**
 * Mi perfil: sesiones, claves y avisos. Lo que puede romperse sin que se
 * note: la URL y el método exactos, y que cada mutación invalide **su** clave;
 * con otra, la pantalla sigue enseñando lo que se acaba de borrar.
 */
import { waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  ajustesKeys,
  useClaves,
  useCrearClave,
  useGuardarEntrega,
  useGuardarPreferencias,
  usePreferencias,
  useRevocarClave,
  useRevocarSesion,
  useRotarClave,
  useSesiones,
} from "@/hooks/use-ajustes";
import { toast } from "@/lib/toast";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { invalidadasPor, lanzar, montar, pedidas, servir } from "./entorno";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { sesiones, clientes, claves, notificaciones } = ajustesKeys;
const PREFERENCIA = { tipo: "pursuit.mention", canal: "email", frecuencia: "off", organization_id: null } as const;
const ENTREGA = { pausa_hasta: null, relevo_user_id: null, resumen_dias: [1, 3], resumen_hora: 8 };
const SIN_PREFERENCIAS = { items: [], defaults: {}, tipos: [] };
const sinRed = () => {
  throw new Error("sin red");
};

describe("lecturas", () => {
  it.each([
    ["las sesiones abiertas", () => useSesiones().data, "sessions", { id: "abc123", actual: true, ip: "1.2.3.4" }],
    ["las claves con su tier", () => useClaves().data, "keys", { id: 1, name: "ci", tier: "standard" }],
    ["las preferencias", () => usePreferencias().data, "notification-preferences", PREFERENCIA],
  ])("lee %s", async (_que, hook: () => unknown, ruta, item) => {
    const fetchMock = servir(() => ({ items: [item] }));
    const { result } = montar(hook);
    await waitFor(() => expect(result.current).toEqual({ items: [item] }));
    expect(pedidas(fetchMock)).toEqual([`GET /api/v1/me/${ruta}`]);
  });
});

describe("mutaciones", () => {
  const ROTADA = { new_token: "tf_nueva", message: "", old_key_expires_at: "2026-10-19" };

  it.each([
    [
      // El id es el hash público: el token crudo quedaría en los logs del proxy.
      "revocar UNA sesión por su id público",
      () => lanzar(useRevocarSesion(), "abc123"),
      { status: "ok" },
      "DELETE /api/v1/me/sessions/abc123",
      sesiones,
    ],
    [
      "crear una clave",
      () => lanzar(useCrearClave(), { name: "ci" }),
      { id: 7, name: "ci", api_key: "tf_secreto" }, // pragma: allowlist secret (literal de stub)
      "POST /api/v1/me/keys",
      claves,
    ],
    [
      "rotar una clave con la gracia elegida",
      () => lanzar(useRotarClave(), { keyId: 7, diasDeGracia: 0 }),
      ROTADA,
      "POST /api/v1/me/keys/rotate?key_id=7&grace_days=0",
      claves,
    ],
    ["revocar UNA clave", () => lanzar(useRevocarClave(), 7), undefined, "DELETE /api/v1/me/keys/7", claves],
    [
      "guardar las preferencias",
      () => lanzar(useGuardarPreferencias(), [PREFERENCIA]),
      { status: "ok" },
      "PUT /api/v1/me/notification-preferences",
      notificaciones,
    ],
    [
      "guardar la pausa y el resumen",
      () => lanzar(useGuardarEntrega(), ENTREGA),
      { status: "ok" },
      "PUT /api/v1/me/notification-preferences/entrega",
      notificaciones,
    ],
    [
      "rotar una clave de la organización",
      () => lanzar(useRotarClave(21), { keyId: 7, diasDeGracia: 1 }),
      ROTADA,
      "POST /api/v1/organizations/21/api-keys/7/rotate?grace_days=1",
      claves,
    ],
    [
      "revocar una clave de la organización",
      () => lanzar(useRevocarClave(21), 7),
      undefined,
      "DELETE /api/v1/organizations/21/api-keys/7",
      claves,
    ],
  ])("%s refresca su listado y solo ese", async (_que, hook, cuerpo, peticion, clave) => {
    const fetchMock = servir(() => cuerpo ?? new Response(null, { status: 204 }));
    const { client, result } = montar(hook);
    client.setQueryData(notificaciones, SIN_PREFERENCIAS);

    const refrescadas = await invalidadasPor(client, [sesiones, clientes, claves, notificaciones], async () => {
      expect(await result.current()).toEqual(cuerpo);
    });

    expect(refrescadas).toEqual([clave]);
    expect(pedidas(fetchMock)).toEqual([peticion]);
  });

  it("crear una clave no usa toasts: ni para el secreto, que es irrecuperable, ni para el fallo", async () => {
    servir(() => ({ id: 7, name: "ci", api_key: "tf_secreto" })); // pragma: allowlist secret (literal de stub)
    const { result } = montar(() => useCrearClave());
    await result.current.mutateAsync({ name: "ci" });
    expect(toast.success).not.toHaveBeenCalled();

    servir(sinRed);
    await expect(result.current.mutateAsync({ name: "ci" })).rejects.toThrow();
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(toast.error).not.toHaveBeenCalled();
  });

  it("una preferencia cambia al pulsar, y si el guardado falla avisa y vuelve atrás", async () => {
    let fallar = () => {};
    servir(() => new Promise((_, reject) => (fallar = () => reject(new Error("500")))));
    const client = crearQueryClientDePrueba();
    client.setQueryData(notificaciones, SIN_PREFERENCIAS);
    const { result } = montar(() => useGuardarPreferencias(), { client });

    result.current.mutate([PREFERENCIA]);
    await waitFor(() =>
      expect(client.getQueryData(notificaciones)).toEqual({ ...SIN_PREFERENCIAS, items: [PREFERENCIA] }),
    );
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(toast.error).not.toHaveBeenCalled();

    fallar();
    await waitFor(() => expect(client.getQueryData(notificaciones)).toEqual(SIN_PREFERENCIAS));
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it("sin haber leído las preferencias también las manda; si falla, avisa y no se inventa ninguna", async () => {
    const fetchMock = servir(sinRed);
    const { client, result } = montar(() => useGuardarPreferencias());
    await expect(result.current.mutateAsync([PREFERENCIA])).rejects.toThrow();
    expect(pedidas(fetchMock)).toEqual(["PUT /api/v1/me/notification-preferences"]);
    expect(client.getQueryData(notificaciones)).toBeUndefined();
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });
});
