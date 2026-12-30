/** Lo que los hooks necesitan que cumpla `apiGet`, el transporte tipado que comparten. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiGet } from "@/lib/api-client";
import { apiResponde } from "@/test/respuesta-api";
import { pedidas } from "./entorno";
import { callCredentials } from "./fetch-call";

afterEach(() => vi.unstubAllGlobals());

describe("apiGet", () => {
  it("pide la ruta del esquema con la cookie de sesión y el fetch global vigente en la llamada", async () => {
    const fetchMock = apiResponde(200, { last_extraction: "2026-08-17T00:00:00Z" });

    const data = await apiGet("/api/v1/meta/last-extraction");

    expect(data.last_extraction).toBe("2026-08-17T00:00:00Z");
    expect(pedidas(fetchMock)).toEqual(["GET /api/v1/meta/last-extraction"]);
    expect(callCredentials(fetchMock.mock.calls[0])).toBe("include");
  });

  it("serializa la query y descarta los parámetros sin valor", async () => {
    const fetchMock = apiResponde(200, {});

    await apiGet("/api/v1/analytics/scoring", {
      params: { query: { limit: 24, exclude_dismissed: true, tecnologia: undefined } },
    });
    await apiGet("/api/v1/watchlist/items", { params: { query: { organization_id: null } } });

    expect(pedidas(fetchMock)).toEqual([
      "GET /api/v1/analytics/scoring?limit=24&exclude_dismissed=true",
      "GET /api/v1/watchlist/items",
    ]);
  });

  it("convierte un error HTTP en ApiError con su status y su detalle", async () => {
    apiResponde(403, { detail: "Sin permiso" });

    const error = await apiGet("/api/v1/webhooks/event-types").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 403, message: "Sin permiso" });
  });
});
