/**
 * «En este dispositivo» (CU-62): activar, probar y quitar los avisos push, y qué se
 * dice donde no se puede. El navegador va doblado; que el aviso salga en pantalla lo
 * hace `public/sw.js` (`src/__tests__/sw.test.ts`).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { type OnUrlUpdateFunction, withNuqsTestingAdapter } from "nuqs/adapters/testing";
import { respuestaDeContrato } from "@/test/contrato";
import dispositivo from "@/test/fixtures/me-notification-preferences-push.json";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";

const sesion = vi.hoisted(() => ({ user: { user_id: 1 } }));
vi.mock("@/lib/auth", () => ({ useSession: () => sesion }));

import { PushAlDia } from "@/components/push-al-dia";
import { quienActivoPush, quitarPush, recordarPush } from "@/lib/avisos-push";
import { EsteDispositivo } from "../este-dispositivo";

const PREFERENCIAS = "/api/v1/me/notification-preferences";
const RUTA = `${PREFERENCIAS}/push`;
const CLAVE = "clave-publica"; // pragma: allowlist secret
const { endpoint, ...CLAVES } = dispositivo;
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Version/18.0 Mobile/15E148 Safari/604.1";

let api: ReturnType<typeof apiDoble>;
let suscrito: { endpoint: string; toJSON: () => unknown; unsubscribe: () => Promise<boolean> } | null;
const subscribe = vi.fn();
const register = vi.fn();
const requestPermission = vi.fn();

function suscribe() {
  suscrito = {
    endpoint,
    toJSON: () => ({ endpoint, expirationTime: null, keys: CLAVES }),
    unsubscribe: async () => {
      suscrito = null;
      return true;
    },
  };
  return suscrito;
}

function permiso(valor: NotificationPermission) {
  vi.stubGlobal("Notification", { permission: valor, requestPermission });
}

/** Lo que ve Safari en una pestaña del iPhone: ni `PushManager` ni avisos. */
function enIPhone({ instalada }: { instalada: boolean }) {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(IPHONE);
  vi.stubGlobal("matchMedia", () => ({ matches: instalada }));
  Reflect.deleteProperty(window, "PushManager");
}

beforeEach(() => {
  localStorage.clear();
  sesion.user.user_id = 1;
  suscrito = null;
  subscribe.mockImplementation(async () => suscribe());
  const pushManager = { subscribe, getSubscription: async () => suscrito };
  register.mockResolvedValue({ pushManager });
  Object.defineProperty(navigator, "serviceWorker", {
    configurable: true,
    value: { register, ready: Promise.resolve({ pushManager }), getRegistration: async () => ({ pushManager }) },
  });
  Object.defineProperty(window, "PushManager", { configurable: true, value: class {} });
  permiso("default");
  requestPermission.mockImplementation(async () => {
    permiso("granted");
    return "granted";
  });
  api = apiDoble({
    [`PUT ${RUTA}`]: [204],
    [`DELETE ${RUTA}`]: [204],
    [`POST ${RUTA}/prueba`]: [200, { enviado: true }],
  });
});

afterEach(() => {
  Reflect.deleteProperty(navigator, "serviceWorker");
  Reflect.deleteProperty(window, "PushManager");
});

const montar = () => render(<EsteDispositivo clavePublica={CLAVE} />, { wrapper: conProveedores() });
const boton = (name: string) => screen.findByRole("button", { name });

async function activado() {
  permiso("granted");
  suscribe();
  recordarPush("1");
  montar();
  return boton("Enviar una de prueba");
}

describe("activar", () => {
  it("no pide permiso ni registra nada hasta que se pulsa, y entonces guarda el dispositivo", async () => {
    montar();
    const activar = await boton("Activar los avisos");
    expect(requestPermission).not.toHaveBeenCalled();
    expect(register).not.toHaveBeenCalled();

    fireEvent.click(activar);
    expect(await boton("Desactivar")).toBeInTheDocument();
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: CLAVE });
    expect(api.llamadas(`PUT ${RUTA}`)[0].cuerpo).toEqual(dispositivo);
  });

  it("si la persona dice que no, explica cómo cambiarlo y no guarda nada", async () => {
    requestPermission.mockImplementation(async () => {
      permiso("denied");
      return "denied";
    });
    montar();
    fireEvent.click(await boton("Activar los avisos"));
    expect(await screen.findByText(/Los tienes bloqueados.*elige Permitir/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(api.llamadas(`PUT ${RUTA}`)).toEqual([]);
  });

  it("si la API no lo guarda, lo dice y sigue sin activar", async () => {
    api.respuestas[`PUT ${RUTA}`] = [429, { detail: "Demasiados cambios seguidos." }];
    montar();
    fireEvent.click(await boton("Activar los avisos"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Demasiados cambios seguidos.");
    expect(await boton("Activar los avisos")).toBeEnabled();
  });

  it("con la clave cambiada, tira la suscripción vieja y hace otra", async () => {
    const vieja = vi.spyOn(suscribe(), "unsubscribe");
    subscribe.mockRejectedValueOnce(new DOMException("otra clave", "InvalidStateError"));
    montar();
    fireEvent.click(await boton("Activar los avisos"));
    expect(await boton("Desactivar")).toBeInTheDocument();
    expect(vieja).toHaveBeenCalled();
  });

  it("si el navegador no puede, no enseña su mensaje en inglés", async () => {
    subscribe.mockRejectedValue(new DOMException("Registration failed - push service error", "AbortError"));
    montar();
    fireEvent.click(await boton("Activar los avisos"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/El navegador no ha podido/);
  });
});

describe("activados", () => {
  it("manda uno de prueba y dice que ha salido", async () => {
    fireEvent.click(await activado());
    expect(await screen.findByText(/Enviada\./)).toBeInTheDocument();
    expect(api.llamadas(`POST ${RUTA}/prueba`)).toHaveLength(1);
  });

  it("si la prueba no sale, lo dice", async () => {
    api.respuestas[`POST ${RUTA}/prueba`] = [200, { enviado: false }];
    fireEvent.click(await activado());
    expect(await screen.findByRole("alert")).toHaveTextContent("No ha salido.");
  });

  it("desactivar los quita del navegador y de la API", async () => {
    await activado();
    fireEvent.click(await boton("Desactivar"));
    expect(await boton("Activar los avisos")).toBeInTheDocument();
    expect(suscrito).toBeNull();
    expect(api.llamadas(`DELETE ${RUTA}`)).toHaveLength(1);
  });

  it("los de otra persona en el mismo navegador no cuentan como tuyos", async () => {
    permiso("granted");
    suscribe();
    recordarPush("2");
    montar();
    expect(await boton("Activar los avisos")).toBeInTheDocument();
  });
});

describe("donde no se puede", () => {
  it("en el iPhone sin instalar da los pasos", async () => {
    enIPhone({ instalada: false });
    montar();
    expect(await screen.findAllByRole("listitem")).toHaveLength(3);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("en un iPhone con la web instalada, falta actualizar iOS", async () => {
    enIPhone({ instalada: true });
    montar();
    expect(await screen.findByText(/Hace falta iOS 16\.4/)).toBeInTheDocument();
  });

  it("bloqueados en el iPhone, manda a sus Ajustes", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue(IPHONE);
    permiso("denied");
    montar();
    expect(await screen.findByText(/Ajustes del iPhone o iPad/)).toBeInTheDocument();
  });

  it("en un navegador sin ellos, dice cuáles sirven", async () => {
    Reflect.deleteProperty(window, "PushManager");
    montar();
    expect(await screen.findByText(/Este navegador no los admite/)).toBeInTheDocument();
  });
});

describe("al entrar", () => {
  const onUrlUpdate = vi.fn<OnUrlUpdateFunction>();

  /** Lo que corre en cada carga del dashboard. */
  async function entrar() {
    permiso("granted");
    suscribe();
    recordarPush("1");
    api.respuestas[`GET ${PREFERENCIAS}`] = [200, { ...respuestaDeContrato(PREFERENCIAS), push_clave_publica: CLAVE }];
    const Proveedores = conProveedores();
    render(
      <Proveedores>
        <PushAlDia />
      </Proveedores>,
      { wrapper: withNuqsTestingAdapter({ searchParams: "?tab=conversacion&org=3", onUrlUpdate }) },
    );
    await waitFor(() => expect(api.llamadas(`GET ${PREFERENCIAS}`)).toHaveLength(1));
  }

  it("quita de la URL la organización que traía el aviso, y deja lo demás", async () => {
    await entrar();
    await waitFor(() => expect(onUrlUpdate).toHaveBeenCalled());
    expect(onUrlUpdate.mock.lastCall![0].queryString).toBe("?tab=conversacion");
  });

  it("quien los activó vuelve a quedar apuntado con su sesión nueva", async () => {
    await entrar();
    await waitFor(() => expect(api.llamadas(`PUT ${RUTA}`)).toHaveLength(1));
    expect(requestPermission).not.toHaveBeenCalled();
  });

  it("si entra otra persona, se quitan los de la anterior", async () => {
    sesion.user.user_id = 2;
    await entrar();
    await waitFor(() => expect(quienActivoPush()).toBeNull());
    await waitFor(() => expect(suscrito).toBeNull());
    expect(api.llamadas(`PUT ${RUTA}`)).toEqual([]);
  });

  it("al cerrar la sesión no queda nada en este navegador", async () => {
    suscribe();
    recordarPush("1");
    await act(() => quitarPush());
    expect(quienActivoPush()).toBeNull();
    expect(suscrito).toBeNull();
  });
});
