/**
 * La cartera de contratos: cada petición va con la organización activa (sin ella el backend
 * contesta con la personal), y lo que se escribe refresca lo que la lee.
 */
import { waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  useCartera,
  useCarteraEventos,
  useCarteraResumen,
  useFijarFechaFin,
  usePrepararRenovacion,
} from "@/hooks/use-cartera";
import { registrarEvento } from "@/lib/analytics";
import { pursuitKeys } from "@/lib/query-keys";
import {
  SIN_RESPUESTA,
  cuerpos,
  elegirOrganizacion,
  invalidadasPor,
  lanzar,
  montar,
  org,
  pedidas,
  servir,
} from "./entorno";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: vi.fn(() => true) }));

const LECTURAS = [
  ["los contratos", () => useCartera(), "/api/v1/pursuits/cartera"],
  ["los totales", () => useCarteraResumen(), "/api/v1/pursuits/cartera/resumen"],
  ["la cronología", () => useCarteraEventos(4), "/api/v1/pursuits/cartera/4/eventos"],
] as const;

beforeEach(() => {
  elegirOrganizacion(7);
  vi.mocked(registrarEvento).mockClear();
});

describe("lecturas", () => {
  it.each(LECTURAS)("%s se piden con la organización activa", async (_que, hook, ruta) => {
    const fetchMock = servir(() => [], [org(7)]);

    const { result } = montar<unknown, unknown>(hook);
    await waitFor(() => expect(result.current).toMatchObject({ isSuccess: true }));

    expect(pedidas(fetchMock, "/cartera")).toEqual([`GET ${ruta}?organization_id=7`]);
  });

  it.each(LECTURAS)("%s esperan a saber cuál es la organización", async (_que, hook) => {
    elegirOrganizacion(null);
    const fetchMock = servir(() => [], SIN_RESPUESTA);

    montar<unknown, unknown>(hook);
    await waitFor(() => expect(pedidas(fetchMock, "/organizations")).toHaveLength(1));

    expect(pedidas(fetchMock, "/cartera")).toEqual([]);
  });

  it("sin contrato elegido no se pide ninguna cronología", async () => {
    const fetchMock = servir(() => [], [org(7)]);

    const { result } = montar(() => useCarteraEventos(null));

    expect(result.current.fetchStatus).toBe("idle");
    expect(pedidas(fetchMock, "/cartera")).toEqual([]);
  });
});

describe("escrituras", () => {
  const LO_QUE_LEE_LA_CARTERA = [pursuitKeys.cartera(7), pursuitKeys.carteraResumen(7), pursuitKeys.agenda];

  it("fijar la fecha de fin la manda a ese contrato y refresca cartera y agenda", async () => {
    const fetchMock = servir(() => ({}), [org(7)]);
    const { client, result } = montar(() => useFijarFechaFin());

    const invalidadas = await invalidadasPor(
      client,
      LO_QUE_LEE_LA_CARTERA,
      lanzar(result.current, { carteraId: 4, fechaFin: "2027-06-30" }),
    );

    expect(pedidas(fetchMock, "/cartera")).toEqual(["PATCH /api/v1/pursuits/cartera/4?organization_id=7"]);
    expect(cuerpos(fetchMock, "PATCH")).toEqual([{ fecha_fin: "2027-06-30" }]);
    expect(invalidadas).toEqual(LO_QUE_LEE_LA_CARTERA);
  });

  it.each([
    ["nueva, y la cuenta como creada", true, [["pursuit_creado", { primera_vez: true, origen: "renovacion" }]]],
    ["que ya existía, y no la vuelve a contar", false, []],
  ])("preparar la renovación devuelve la oportunidad %s", async (_caso, creada, eventos) => {
    const fetchMock = servir(() => ({ creada, pursuit_id: 12 }), [org(7)]);
    const { client, result } = montar(() => usePrepararRenovacion());

    const invalidadas = await invalidadasPor(
      client,
      LO_QUE_LEE_LA_CARTERA,
      lanzar(result.current, { carteraId: 4, licitacionId: "LIC-9" }),
    );

    expect(pedidas(fetchMock, "/cartera")).toEqual(["POST /api/v1/pursuits/cartera/4/renovacion?organization_id=7"]);
    expect(cuerpos(fetchMock, "POST")).toEqual([{ licitacion_id: "LIC-9" }]);
    expect(vi.mocked(registrarEvento).mock.calls).toEqual(eventos);
    expect(invalidadas).toEqual(LO_QUE_LEE_LA_CARTERA);
  });
});
