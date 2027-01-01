import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  conectarSumideroDeErrores,
  reportError,
  reiniciarReporteErrores,
  type OrigenError,
  type SumideroDeErrores,
} from "@/lib/report-error";

const ENDPOINT = "/api/v1/security/client-error";

const fetchMock = vi.fn();
const sumidero = vi.fn<SumideroDeErrores>();
let consoleSpy: ReturnType<typeof vi.spyOn>;
let debugSpy: ReturnType<typeof vi.spyOn>;

const crudoEnviado = () => String((fetchMock.mock.calls[0]?.[1] as RequestInit).body);
const cuerpoEnviado = () => JSON.parse(crudoEnviado()) as Record<string, unknown>;

/** jsdom no trae `sendBeacon`: sin esta llamada, el camino activo es el respaldo `fetch`. */
function conBeacon(implementacion: () => boolean) {
  const beacon = vi.fn(implementacion);
  Object.defineProperty(window.navigator, "sendBeacon", { value: beacon, configurable: true });
  return beacon;
}

beforeEach(() => {
  consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});
  debugSpy = vi.spyOn(console, "debug").mockImplementation(() => {});
  reiniciarReporteErrores();
  // Con `NODE_ENV=test` el reporter no hace red a propósito.
  vi.stubEnv("NODE_ENV", "production");
  fetchMock.mockReset().mockResolvedValue({ ok: true });
  vi.stubGlobal("fetch", fetchMock);
  sumidero.mockReset();
  conectarSumideroDeErrores(sumidero);
});

afterEach(() => {
  Reflect.deleteProperty(window.navigator, "sendBeacon");
  conectarSumideroDeErrores(null);
});

describe("reportError · consola", () => {
  it.each([
    ["un Error", new Error("test error"), "test error", undefined],
    ["una cadena, con datos extra", "msg", "msg", { userId: "123" }],
    ["un número", 42, "Unknown error", undefined],
    ["un objeto", { code: 500 }, "Unknown error", undefined],
    ["un símbolo", Symbol("raro"), "Unknown error", undefined],
  ])("en desarrollo escribe %s, y ese mismo mensaje se envía", (_caso, error, mensaje, extra) => {
    vi.stubEnv("NODE_ENV", "development");
    reportError("MyContext", error, extra);
    expect(consoleSpy).toHaveBeenCalledWith("[MyContext]", mensaje, extra ?? "");
    expect(cuerpoEnviado().message).toBe(mensaje);
  });

  it("fuera de desarrollo sólo deja la pila, y sólo si la hay", () => {
    const sinPila = new Error("no stack");
    sinPila.stack = undefined;
    reportError("Ctx", sinPila);
    expect(debugSpy).not.toHaveBeenCalled();

    const err = new Error("prod error");
    reportError("Ctx", err);
    expect(debugSpy).toHaveBeenCalledWith(err.stack);
    expect(consoleSpy).not.toHaveBeenCalled();
  });
});

describe("reportError · envío al backend", () => {
  it("en el entorno de test no envía nada ni llama al sumidero", () => {
    vi.stubEnv("NODE_ENV", "test");
    reportError("Ctx", new Error("boom"));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(sumidero).not.toHaveBeenCalled();
  });

  it("postea mensaje, origen, contexto, pila y digest al endpoint propio, sin cookie de sesión", () => {
    const err = Object.assign(new Error("algo reventó"), { digest: "1a2b3c" });
    reportError("ConsoleRail.logout", err, undefined, "onerror");

    expect(fetchMock).toHaveBeenCalledExactlyOnceWith(
      ENDPOINT,
      expect.objectContaining({ method: "POST", keepalive: true, credentials: "omit" }),
    );
    expect(cuerpoEnviado()).toMatchObject({
      message: "algo reventó",
      source: "onerror",
      context: "ConsoleRail.logout",
      stack: expect.stringMatching(/.+/),
      digest: "1a2b3c",
    });
  });

  it("el `extra` del call-site no viaja ni al endpoint ni al sumidero", () => {
    reportError("Ctx", new Error("boom"), {
      email: "persona@example.com",
      formulario: { nif: "B12345678" }, // pragma: allowlist secret — NIF ficticio: se comprueba que NO viaja
    });
    for (const enviado of [crudoEnviado(), JSON.stringify(sumidero.mock.calls)]) {
      expect(enviado).not.toContain("persona@example.com");
      expect(enviado).not.toContain("B12345678"); // pragma: allowlist secret
    }
    expect(cuerpoEnviado()).not.toHaveProperty("extra");
  });

  it("envía el pathname pero nunca la query string", () => {
    window.history.replaceState({}, "", "/mercado?tecnologia=SAP&empresa=Acme");
    reportError("Ctx", new Error("boom"));
    expect(cuerpoEnviado().path).toBe("/mercado");
    expect(crudoEnviado()).not.toMatch(/SAP|Acme/);
    window.history.replaceState({}, "", "/");
  });

  it("del dossier compartido envía la pantalla, no el enlace", () => {
    window.history.replaceState({}, "", "/compartido/SECRETO");
    reportError("Ctx", new Error("boom"));
    expect(cuerpoEnviado().path).toBe("/compartido/[token]");
    expect(crudoEnviado()).not.toContain("SECRETO");
    window.history.replaceState({}, "", "/");
  });

  it("deduplica el mismo error, en los dos destinos, hasta que pasa la ventana", () => {
    vi.useFakeTimers();
    for (let i = 0; i < 500; i += 1) reportError("Ctx", new Error("el mismo de siempre"));
    vi.advanceTimersByTime(30_000);
    reportError("Ctx", new Error("el mismo de siempre"));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(sumidero).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(6 * 60_000);
    reportError("Ctx", new Error("el mismo de siempre"));
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it.each<[string, [string, OrigenError], [string, OrigenError]]>([
    ["mensajes distintos aunque compartan contexto", ["uno", "manual"], ["dos", "manual"]],
    ["el mismo mensaje bajo orígenes distintos", ["igual", "onerror"], ["igual", "unhandledrejection"]],
  ])("distingue %s", (_caso, ...errores) => {
    for (const [mensaje, origen] of errores) reportError("Ctx", new Error(mensaje), undefined, origen);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("corta un bucle de mensajes siempre distintos, y recupera presupuesto al pasar la ventana", () => {
    vi.useFakeTimers();
    for (let i = 0; i < 50; i += 1) reportError("Ctx", new Error(`fallo número ${i}`));
    expect(fetchMock).toHaveBeenCalledTimes(8);
    vi.advanceTimersByTime(61_000);
    reportError("Ctx", new Error("un rato después"));
    expect(fetchMock).toHaveBeenCalledTimes(9);
  });

  it("recorta mensaje y stack antes de enviarlos", () => {
    const err = new Error("x".repeat(5000));
    err.stack = "y".repeat(50_000);
    reportError("Ctx", err);
    expect(cuerpoEnviado()).toMatchObject({ message: "x".repeat(300), stack: "y".repeat(2000) });
  });

  it("prefiere sendBeacon cuando existe", () => {
    const beacon = conBeacon(() => true);
    reportError("Ctx", new Error("boom"));
    expect(beacon).toHaveBeenCalledExactlyOnceWith(ENDPOINT, expect.any(Blob));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    ["rechaza el envío (cola llena)", () => false],
    [
      "lanza",
      () => {
        throw new Error("cuota de beacons agotada");
      },
    ],
  ])("cae a fetch, sin lanzar, cuando sendBeacon %s", (_caso, beacon) => {
    conBeacon(beacon);
    expect(() => reportError("Ctx", new Error("boom"))).not.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("no lanza si fetch lanza de forma síncrona", () => {
    fetchMock.mockImplementation(() => {
      throw new Error("sin red");
    });
    expect(() => reportError("Ctx", new Error("boom"))).not.toThrow();
  });

  it("no deja una promesa rechazada sin manejar cuando fetch falla", async () => {
    fetchMock.mockImplementation(() => Promise.reject(new Error("429")));
    const alRechazo = vi.fn();
    window.addEventListener("unhandledrejection", alRechazo);
    try {
      expect(() => reportError("Ctx", new Error("boom"))).not.toThrow();
      await new Promise((resolve) => setTimeout(resolve, 0));
      expect(alRechazo).not.toHaveBeenCalled();
    } finally {
      window.removeEventListener("unhandledrejection", alRechazo);
    }
  });

  it("no lanza aunque console.error reviente", () => {
    vi.stubEnv("NODE_ENV", "development");
    consoleSpy.mockImplementation(() => {
      throw new Error("consola rota");
    });
    expect(() => reportError("Ctx", new Error("boom"))).not.toThrow();
  });
});

/** El segundo destino (Sentry, conectado desde `instrumentation-client`): el módulo no importa el SDK. */
describe("reportError · sumidero", () => {
  it.each<OrigenError>(["manual", "global-error"])("recibe tal cual un error de origen «%s»", (origen) => {
    const err = new Error("boom");
    reportError("DashboardError", err, undefined, origen);
    expect(sumidero).toHaveBeenCalledExactlyOnceWith(err, { contexto: "DashboardError", origen });
  });

  it("no recibe los que el SDK ya engancha por su cuenta, que al endpoint propio sí llegan", () => {
    reportError("window.onerror", new Error("uno"), undefined, "onerror");
    reportError("unhandledrejection", new Error("dos"), undefined, "unhandledrejection");
    expect(sumidero).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("si lanza, el reporte al endpoint propio sale igual", () => {
    sumidero.mockImplementation(() => {
      throw new Error("sumidero roto");
    });
    expect(() => reportError("Ctx", new Error("boom"))).not.toThrow();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("desconectado no recibe nada", () => {
    conectarSumideroDeErrores(null);
    reportError("Ctx", new Error("boom"));
    expect(sumidero).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
