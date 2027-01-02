/**
 * Política de reintentos y agrupación de avisos (`lib/query-feedback.ts`).
 *
 * La API corre en Render con spin-down y Resumen dispara ~28 peticiones por
 * carga: un arranque en frío tiene que leerse como «el servidor está
 * despertando», no como 28 avisos de «la aplicación está rota».
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import {
  esErrorTransitorio,
  debeReintentar,
  retrasoDeReintento,
  notifyQueryError,
  reiniciarAgrupacionDeAvisos,
  MAX_REINTENTOS_TRANSITORIOS,
  TIPO_CONSULTA_CANCELADA,
} from "@/lib/query-feedback";
import { ApiError } from "@/lib/api-client";

vi.mock("@/lib/toast", () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}));

import { toast } from "@/lib/toast";

/** El `Failed to fetch` que lanza el navegador cuando ni se conecta. */
const errorDeRed = () => new TypeError("Failed to fetch");
/** El de la API, con su `type`. */
const error500 = () => new ApiError(500, "Internal", "https://licitaciones-sap/errors/internal-server-error");
const abortado = Object.assign(new Error("The operation was aborted"), { name: "AbortError" });

describe("esErrorTransitorio", () => {
  it.each([
    errorDeRed(),
    new TypeError("Load failed"),
    new Error("NetworkError when attempting to fetch"),
    new ApiError(500, "boom"),
    new ApiError(502, "bad gateway"),
    new ApiError(503, "Service Unavailable"),
    new ApiError(504, "gateway timeout"),
    new ApiError(408, "request timeout"),
  ])("sí: %s", (error) => {
    expect(esErrorTransitorio(error)).toBe(true);
  });

  it.each([
    ["un 400", new ApiError(400, "bad request")],
    ["un 403", new ApiError(403, "forbidden")],
    ["un 404", new ApiError(404, "not found")],
    ["un 422", new ApiError(422, "unprocessable")],
    ["un 429: el rate-limit pide menos peticiones, no más", new ApiError(429, "too many requests")],
    [
      "una consulta cancelada por statement_timeout: se cortaría en el mismo punto",
      new ApiError(503, "La consulta tardó demasiado.", TIPO_CONSULTA_CANCELADA),
    ],
    ["una petición abortada", abortado],
    ["una cadena suelta", "cadena suelta"],
    ["null", null],
  ])("no: %s", (_caso, error) => {
    expect(esErrorTransitorio(error)).toBe(false);
  });
});

describe("debeReintentar", () => {
  it("reintenta un fallo de red hasta el tope y ni una vez más", () => {
    // query-core evalúa `retry(failureCount, error)` ANTES del `failureCount++`:
    // el primer fallo llega con 0.
    for (let fallos = 0; fallos < MAX_REINTENTOS_TRANSITORIOS; fallos++) {
      expect(debeReintentar(fallos, errorDeRed())).toBe(true);
    }
    expect(debeReintentar(MAX_REINTENTOS_TRANSITORIOS, errorDeRed())).toBe(false);
  });

  it("un 500 lo contesta la API: un reintento, y el error se ve en un segundo y no en quince", () => {
    expect(debeReintentar(0, error500())).toBe(true);
    expect(debeReintentar(1, error500())).toBe(false);
    // El 502 del proxy, o el 500 sin `type` del de Next, sí pueden ser una API que está arrancando.
    expect(debeReintentar(1, new ApiError(502, "bad gateway"))).toBe(true);
    expect(debeReintentar(1, new ApiError(500, "Internal Server Error"))).toBe(true);
  });

  it("NO reintenta un 400: la respuesta sería idéntica", () => {
    expect(debeReintentar(1, new ApiError(400, "bad request"))).toBe(false);
  });
});

describe("retrasoDeReintento", () => {
  it("dobla desde 1 s en los reintentos que se piden: 15 s en total, el orden de un arranque en frío", () => {
    const esperas = Array.from({ length: MAX_REINTENTOS_TRANSITORIOS }, (_, i) => retrasoDeReintento(i));
    expect(esperas).toEqual([1000, 2000, 4000, 8000]);
  });

  it("está acotado: no espera más de 8s por intento", () => {
    expect(retrasoDeReintento(10)).toBe(8000);
  });
});

describe("agrupación de avisos", () => {
  /** Opciones con las que se llamó a `toast.error` en la enésima invocación. */
  const opcionesDelToast = (indice: number) =>
    vi.mocked(toast.error).mock.calls[indice]?.[1] as { id?: string; description?: string };

  beforeEach(reiniciarAgrupacionDeAvisos);

  it("colapsa N fallos por la misma causa en un solo aviso", () => {
    for (let i = 0; i < 28; i++) notifyQueryError(errorDeRed());

    // Un único `id` de Sonner ⇒ un único toast visible, actualizado en sitio.
    expect(new Set(vi.mocked(toast.error).mock.calls.map((_llamada, i) => opcionesDelToast(i).id)).size).toBe(1);
    expect(opcionesDelToast(27).description).toContain("28 peticiones afectadas");
  });

  it("un fallo aislado sigue avisando, sin recuento", () => {
    notifyQueryError(new ApiError(404, "No encontrado"));
    expect(toast.error).toHaveBeenCalledExactlyOnceWith(
      "Error al cargar datos",
      expect.objectContaining({ description: "No existe o ya no está disponible." }),
    );
  });

  it("dos causas distintas siguen siendo dos incidentes", () => {
    notifyQueryError(new ApiError(404, "No encontrado"));
    notifyQueryError(new ApiError(403, "Sin permiso"));
    expect(opcionesDelToast(0).id).not.toBe(opcionesDelToast(1).id);
  });

  it("un 500 sí ha tenido respuesta: no se dice que el servidor no responde", () => {
    notifyQueryError(error500());
    expect(toast.error).toHaveBeenCalledExactlyOnceWith(
      "Error al cargar datos",
      expect.objectContaining({ description: "Error del servidor. Vuelve a intentarlo en unos segundos." }),
    );
  });

  it("el aviso de 'no responde' cuenta lo ya ocurrido, no promete que vaya a funcionar", () => {
    notifyQueryError(new ApiError(504, "gateway timeout"));
    expect(toast.error).toHaveBeenCalledWith(
      "El servidor no responde",
      expect.objectContaining({ description: expect.stringContaining("tras varios reintentos") }),
    );
  });
});
