import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, hydrate } from "@tanstack/react-query";
import { apiResponde, respuesta } from "@/test/respuesta-api";

const cabeceras = vi.hoisted(() => ({ actual: new Headers() }));
vi.mock("next/headers", () => ({ headers: async () => cabeceras.actual }));

import {
  CABECERA_SECRETO_ORIGEN,
  PRESUPUESTO_PREFETCH_MS,
  cabecerasHaciaApi,
  prefetchEnServidor,
} from "@/lib/server-prefetch";

const CONSULTA = { queryKey: ["x"], path: "/api/v1/x" };

/** La caché del cliente tras hidratar lo que trajo el servidor. */
async function hidratar(...consultas: Parameters<typeof prefetchEnServidor>[0]): Promise<QueryClient> {
  const client = new QueryClient();
  hydrate(client, await prefetchEnServidor(consultas));
  return client;
}

beforeEach(() => {
  cabeceras.actual = new Headers({ cookie: "session=abc; csrf_token=xyz" });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("prefetchEnServidor", () => {
  it("pide cada consulta al backend con la cookie de la request y la deja hidratable", async () => {
    vi.stubEnv("API_BASE_URL", "https://api.example.test");
    // `AbortSignal.timeout` usa temporizadores nativos que los fake timers no
    // mueven: se comprueba que la señal que viaja es la del presupuesto.
    const signal = new AbortController().signal;
    const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValue(signal);
    const fetchMock = apiResponde(200, { total: 3 });

    const client = await hidratar({ queryKey: ["analytics"], path: "/api/v1/analytics/overview?q=erp" });

    expect(fetchMock).toHaveBeenCalledExactlyOnceWith("https://api.example.test/api/v1/analytics/overview?q=erp", {
      headers: expect.objectContaining({ cookie: "session=abc; csrf_token=xyz" }),
      cache: "no-store",
      signal,
    });
    expect(timeout).toHaveBeenCalledWith(PRESUPUESTO_PREFETCH_MS);
    expect(client.getQueryData(["analytics"])).toEqual({ total: 3 });
  });

  it("aplica `transformar` antes de cachear, igual que el `queryFn` del hook", async () => {
    apiResponde(200, { ids: ["a", "b"] });
    const transformar = (cuerpo: unknown) => (cuerpo as { ids: string[] }).ids;

    expect((await hidratar({ ...CONSULTA, transformar })).getQueryData(["x"])).toEqual(["a", "b"]);
  });

  it("una consulta que falla no se hidrata y no tumba a las demás", async () => {
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.includes("/lenta")) throw new DOMException("timeout", "TimeoutError");
      return url.includes("/roto") ? respuesta(503, { detail: "boom" }) : respuesta(200, { ok: 1 });
    });

    const client = await hidratar(
      { queryKey: ["roto"], path: "/api/v1/roto" },
      { queryKey: ["lenta"], path: "/api/v1/lenta" },
      { queryKey: ["sano"], path: "/api/v1/sano" },
    );

    expect(client.getQueryData(["sano"])).toEqual({ ok: 1 });
    expect(client.getQueryState(["roto"])).toBeUndefined();
    expect(client.getQueryState(["lenta"])).toBeUndefined();
  });

  it("sin cookie no pide nada: una petición anónima sólo devolvería 401", async () => {
    cabeceras.actual = new Headers();
    const fetchMock = apiResponde(200, {});

    expect((await prefetchEnServidor([CONSULTA])).queries).toEqual([]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("el presupuesto es corto: subirlo retendría el HTML entero por una API lenta o fría", () => {
    expect(PRESUPUESTO_PREFETCH_MS).toBeLessThanOrEqual(600);
  });

  it("espera a sus consultas: no deshidrata ninguna pendiente", async () => {
    // Una promesa deshidratada se resolvería al hidratar y `useQuery` pintaría
    // el dato donde el HTML del servidor pintó el esqueleto.
    vi.stubGlobal("fetch", () => new Promise((resolver) => setTimeout(() => resolver(respuesta(200, { ok: 1 })), 20)));

    const { queries } = await prefetchEnServidor([CONSULTA]);

    expect(queries).toHaveLength(1);
    expect(queries[0].state.status).toBe("success");
    expect(queries[0]).not.toHaveProperty("promise");
  });
});

/** Con el secreto, la API cuenta estas llamadas por la IP del visitante y no por la del servidor de Next. */
describe("secreto de origen hacia la API", () => {
  const SECRETO = "s".repeat(64);

  it.each([
    ["con API_ORIGIN_SECRET manda el secreto y el x-real-ip de la request", SECRETO],
    ["sin la variable no manda ni el secreto ni la IP", ""],
  ])("%s", async (_caso, secreto) => {
    vi.stubEnv("API_ORIGIN_SECRET", secreto);
    cabeceras.actual = new Headers({ cookie: "session=abc", "x-real-ip": "81.33.120.45" });
    const fetchMock = apiResponde(200, {});

    await prefetchEnServidor([CONSULTA]);

    expect(fetchMock.mock.calls[0][1]?.headers).toEqual({
      cookie: "session=abc",
      accept: "application/json",
      ...(secreto && { "x-tf-origin-secret": secreto, "x-real-ip": "81.33.120.45" }),
    });
  });

  it("no reenvía cabeceras de la request que no sean la cookie y la IP", () => {
    vi.stubEnv("API_ORIGIN_SECRET", SECRETO);
    const entrantes = new Headers({
      cookie: "session=abc",
      [CABECERA_SECRETO_ORIGEN]: "falso", // pragma: allowlist secret -- valor de prueba
      "x-forwarded-for": "6.6.6.6",
    });
    expect(cabecerasHaciaApi("session=abc", entrantes)).toEqual({
      cookie: "session=abc",
      accept: "application/json",
      [CABECERA_SECRETO_ORIGEN]: SECRETO,
    });
  });
});
