/** `apiGet` no se prueba aquí: lo ejercitan los tests de los hooks. */
import { describe, it, expect, vi } from "vitest";

import {
  getCsrfToken,
  apiMutate,
  ApiError,
  errorDeRespuesta,
  esAborto,
  fetchBlobWithAuth,
  fetchWithAuth,
  mensajePorEstado,
} from "@/lib/api-client";
import { apiResponde, respuesta } from "@/test/respuesta-api";

const TIMEOUT = "https://licitaciones-sap/errors/query-timeout";

const cookie = (valor: string) => vi.spyOn(document, "cookie", "get").mockReturnValue(valor);

function doblarLocation() {
  const location = { href: "", pathname: "/mi-watchlist", search: "" };
  vi.stubGlobal("window", { ...globalThis.window, location });
  return location;
}

/** El error con el que rechaza la promesa. */
const fallo = (promesa: Promise<unknown>) => promesa.catch((e: unknown) => e) as Promise<ApiError>;

describe("getCsrfToken", () => {
  it.each([
    ["", null],
    ["csrf_token=abc123", "abc123"],
    ["session=xyz; csrf_token=tok456; other=val", "tok456"],
    ["csrf_token=hello%20world", "hello world"],
    ["session=abc; user=daniel", null],
  ])("con la cookie «%s» devuelve %s", (valor, esperado) => {
    cookie(valor);
    expect(getCsrfToken()).toBe(esperado);
  });

  it("en el servidor, sin `document`, devuelve null", () => {
    vi.stubGlobal("document", undefined);
    expect(getCsrfToken()).toBeNull();
  });
});

describe("ApiError", () => {
  it("es un Error con nombre, estado y mensaje", () => {
    const err = new ApiError(422, "Validation error");
    expect(err).toBeInstanceOf(Error);
    expect(err).toMatchObject({ name: "ApiError", status: 422, message: "Validation error" });
  });

  it.each([
    ["fetchWithAuth", (url: string) => fetchWithAuth(url), "GET"],
    ["fetchWithAuth con signal", (url: string) => fetchWithAuth(url, { signal: new AbortController().signal }), "GET"],
    ["apiMutate", (url: string) => apiMutate("DELETE", url), "DELETE"],
  ])("%s conserva `detail` y `type`, y guarda la ruta sin origen ni query", async (_nombre, llamar, metodo) => {
    apiResponde(503, { type: TIMEOUT, title: "Query Timeout", detail: "La consulta tardó demasiado." });

    const error = await fallo(llamar("http://localhost:3000/api/v1/empresas/8?q=x"));

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 503,
      tipo: TIMEOUT,
      message: "La consulta tardó demasiado.",
      ruta: `${metodo} /api/v1/empresas/8`,
    });
  });
});

describe("fetchBlobWithAuth", () => {
  it("devuelve el cuerpo sin leerlo como JSON, y el POST lleva su CSRF", async () => {
    cookie("csrf_token=abc");
    const fetchMock = apiResponde(200, "a;b");
    const blob = await fetchBlobWithAuth("/x", { method: "POST", body: "{}" });
    await expect(blob.text()).resolves.toContain("a;b");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      method: "POST",
      credentials: "include",
      headers: { "X-CSRF-Token": "abc" },
      body: "{}",
    });
  });

  it("si falla, lanza el ApiError con lo que dijo la API", async () => {
    apiResponde(503, { type: TIMEOUT, detail: "La consulta tardó demasiado." });
    expect(await fallo(fetchBlobWithAuth("/api/v1/me/data"))).toMatchObject({
      status: 503,
      message: "La consulta tardó demasiado.",
      ruta: "GET /api/v1/me/data",
    });
  });
});

describe("errorDeRespuesta", () => {
  it("arma el ApiError con el `detail`, el `type` y la ruta sin query", async () => {
    const error = await errorDeRespuesta(
      respuesta(403, { type: TIMEOUT, detail: "CSRF token mismatch" }),
      "POST",
      "/api/v1/ask?debug=1",
    );

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({
      status: 403,
      message: "CSRF token mismatch",
      tipo: TIMEOUT,
      ruta: "POST /api/v1/ask",
    });
  });

  it.each([
    ["un `type` que no es texto", JSON.stringify({ type: 42 })],
    ["un cuerpo que no es JSON", "Gateway Timeout"],
  ])("con %s queda sin tipo y con el mensaje de reserva", async (_caso, cuerpo) => {
    const error = await errorDeRespuesta(new Response(cuerpo, { status: 504 }), "GET", "/api/v1/algo");

    expect(error.message).toBe(mensajePorEstado(504));
    expect(error.tipo).toBeUndefined();
  });

  it("solo describe el fallo: un 401 no redirige, eso lo decide quien llama", async () => {
    const location = doblarLocation();

    const error = await errorDeRespuesta(respuesta(401, { detail: "No autenticado." }), "POST", "/x");

    expect(error.status).toBe(401);
    expect(location.href).toBe("");
  });
});

describe("mensajePorEstado", () => {
  it.each([
    [403, "No tienes permiso para ver esto."],
    [404, "No existe o ya no está disponible."],
    [422, "Algún filtro no es válido; revísalo."],
    [500, "Error del servidor. Vuelve a intentarlo en unos segundos."],
    [503, "Error del servidor. Vuelve a intentarlo en unos segundos."],
  ])("%i → %s", (status, esperado) => {
    expect(mensajePorEstado(status)).toBe(esperado);
  });

  it.each([400, 401, 403, 404, 408, 409, 413, 418, 422, 429, 500, 502, 503, 504])(
    "%i no devuelve jerga ni inglés («API error», statusText)",
    (status) => {
      expect(mensajePorEstado(status)).not.toMatch(/API|error:|Unknown|Not Found|Service/);
      expect(mensajePorEstado(status)).toMatch(/\.$/);
    },
  );
});

describe("fetchWithAuth — cancelación", () => {
  const abortado = () => new DOMException("The operation was aborted.", "AbortError");

  it("pasa el signal a fetch", async () => {
    const fetchMock = apiResponde(200, { ok: true });
    const { signal } = new AbortController();

    await fetchWithAuth("/api/v1/algo", { signal });

    expect(fetchMock.mock.calls[0][1]?.signal).toBe(signal);
  });

  it("una petición abortada en vuelo sale como AbortError, no como ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abortado()));

    const error = await fallo(fetchWithAuth("/api/v1/algo", { signal: new AbortController().signal }));

    expect(esAborto(error)).toBe(true);
    expect(error).not.toBeInstanceOf(ApiError);
  });

  it("si se aborta mientras se lee el cuerpo de un error, gana la cancelación", async () => {
    const controller = new AbortController();
    const json = () => {
      controller.abort();
      return Promise.reject(abortado());
    };
    const respuesta = { ok: false, status: 503, headers: new Headers(), json };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(respuesta));

    const error = await fallo(fetchWithAuth("/api/v1/algo", { signal: controller.signal }));

    expect(esAborto(error)).toBe(true);
    expect(error).not.toBeInstanceOf(ApiError);
  });
});

describe("fetchWithAuth — CSRF", () => {
  // Hasta 2026-08 las mutaciones que pasaban por aquí viajaban sin token.
  it.each([
    ["una mutación lo manda", "POST", "mytoken"],
    ["una lectura no, aunque el método venga en minúsculas", "get", undefined],
  ])("%s", async (_caso, method, esperado) => {
    cookie("csrf_token=mytoken");
    const fetchMock = apiResponde(200, {});

    await fetchWithAuth("/api/v1/algo", { method });

    expect((fetchMock.mock.calls[0][1]?.headers as Record<string, string>)["X-CSRF-Token"]).toBe(esperado);
  });
});

describe("esAborto", () => {
  it.each([
    ["un DOMException AbortError", new DOMException("aborted", "AbortError"), true],
    ["un Error con ese nombre", Object.assign(new Error("aborted"), { name: "AbortError" }), true],
    ["un ApiError", new ApiError(500, "boom"), false],
    ["un fallo de red", new TypeError("Failed to fetch"), false],
    ["null", null, false],
    ["un texto", "AbortError", false],
  ])("%s", (_caso, error, esperado) => {
    expect(esAborto(error)).toBe(esperado);
  });
});

describe("apiMutate", () => {
  it.each(["POST", "PUT", "PATCH", "DELETE"] as const)(
    "%s manda el cuerpo en JSON con la cookie y devuelve el JSON de la respuesta",
    async (method) => {
      const fetchMock = apiResponde(200, { data: [1, 2, 3] });

      await expect(apiMutate(method, "/api/test", { name: "test", count: 42 })).resolves.toEqual({ data: [1, 2, 3] });

      // Comparación exacta: sin cookie `csrf_token` no viaja `X-CSRF-Token`.
      expect(fetchMock.mock.calls).toEqual([
        [
          "/api/test",
          {
            method,
            credentials: "include",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: "test", count: 42 }),
          },
        ],
      ]);
    },
  );

  it("sin cuerpo no manda ninguno, y con la cookie csrf_token añade su cabecera", async () => {
    cookie("csrf_token=mytoken");
    const fetchMock = apiResponde(200, {});

    await apiMutate("DELETE", "/api/resource/1");

    expect(fetchMock.mock.calls[0][1]).toMatchObject({ body: undefined, headers: { "X-CSRF-Token": "mytoken" } });
  });

  it.each([
    ["el `detail` de la API", 403, JSON.stringify({ detail: "Forbidden" }), "Forbidden"],
    ["el de reserva si el cuerpo no trae `detail`", 500, "{}", mensajePorEstado(500)],
    ["el de reserva y no el `title` en inglés", 429, '{"title":"Too Many Requests"}', mensajePorEstado(429)],
    ["el de reserva y no el statusText si no es JSON", 503, "Service Unavailable", mensajePorEstado(503)],
  ])("el mensaje del error es %s", async (_caso, status, cuerpo, message) => {
    vi.stubGlobal("fetch", async () => new Response(cuerpo, { status, statusText: "Service Unavailable" }));

    const error = await fallo(apiMutate("POST", "/api/bad"));

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status, message });
  });

  it("un 401 lleva a /login conservando el destino y lanza ApiError", async () => {
    const location = doblarLocation();
    apiResponde(401, {});

    await expect(apiMutate("POST", "/api/protected")).rejects.toMatchObject({
      status: 401,
      message: "Session expired",
    });

    expect(location.href).toBe(`/login?redirect=${encodeURIComponent("/mi-watchlist")}`);
  });

  // Con el pathname de otra pantalla: en /login la redirección ya no hace nada.
  it.each(["/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/totp/verify"])(
    "un 401 de %s es el error del formulario, no una sesión caducada: no redirige",
    async (ruta) => {
      const location = doblarLocation();
      apiResponde(401, { detail: "Credenciales incorrectas" });

      await expect(apiMutate("POST", ruta, {})).rejects.toMatchObject({
        status: 401,
        message: "Credenciales incorrectas",
      });

      expect(location.href).toBe("");
    },
  );
});
