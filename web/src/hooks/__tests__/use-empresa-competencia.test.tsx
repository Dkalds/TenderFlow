/** Las peticiones del dossier de un competidor: adjudicaciones por páginas, «contra mí» y socios de UTE. */
import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { todasLasAdjudicaciones, useBatallasContraMi, useSociosUte } from "@/hooks/use-empresa-competencia";
import { elegirOrganizacion, limpiar, montar, org, partida, pedidas, servir } from "./entorno";

beforeEach(() => elegirOrganizacion(3));
afterEach(limpiar);

describe("todasLasAdjudicaciones", () => {
  it("sigue por offset con el paso que devolvió la primera página, conservando los filtros", async () => {
    const fetchMock = servir((url) => {
      const offset = Number(new URLSearchParams(url.split("?")[1]).get("offset"));
      // El backend recorta el limit a 2: el paso es 2, no 500.
      const items = offset < 5 ? [{ licitacion_id: `L${offset}` }, { licitacion_id: `L${offset + 1}` }] : [];
      return { items: items.slice(0, 5 - offset), total: 5 };
    });

    const filas = await todasLasAdjudicaciones(9, "q=sap&sort=fecha_desc");

    expect(filas.map((f) => f.licitacion_id)).toEqual(["L0", "L1", "L2", "L3", "L4"]);
    expect(pedidas(fetchMock).map(partida)).toEqual(
      ["0", "2", "4"].map((offset) => [
        "GET /api/v1/competitive/empresas/9/adjudicaciones",
        { q: "sap", sort: "fecha_desc", limit: "500", offset },
      ]),
    );
  });
});

describe("useBatallasContraMi", () => {
  it("manda la organización y, con varias identidades, el grupo", async () => {
    const fetchMock = servir(() => ({ batallas: [] }), [org(3)]);
    const { result } = montar(() => useBatallasContraMi("12", 24, [12, 15]));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(pedidas(fetchMock, "/competitive").map(partida)).toEqual([
      ["GET /api/v1/competitive/empresas/12/contra-mi", { meses: "24", organization_id: "3", empresa_ids: "12,15" }],
    ]);
  });
});

describe("useSociosUte", () => {
  it("sin prefijo CPV no pide nada", () => {
    const fetchMock = servir(() => ({}), [org(3)]);
    const { result } = montar(() => useSociosUte(null, "Madrid", 5));
    expect(result.current.fetchStatus).toBe("idle");
    expect(pedidas(fetchMock, "/partners")).toEqual([]);
  });

  it("con segmento pide el CPV, la CCAA y el límite, y otro límite es otra petición", async () => {
    const fetchMock = servir(() => ({ socios: [], lideres: [] }), [org(3)]);
    const { client, result } = montar(() => useSociosUte("7221", null, 5));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const conMas = montar(() => useSociosUte("7221", "Madrid", 10), { client });
    await waitFor(() => expect(conMas.result.current.isSuccess).toBe(true));
    const conMenos = montar(() => useSociosUte("7221", "Madrid", 5), { client });
    await waitFor(() => expect(conMenos.result.current.isSuccess).toBe(true));

    expect(pedidas(fetchMock, "/partners").map(partida)).toEqual([
      ["GET /api/v1/competitive/partners", { cpv: "7221", limit: "5" }],
      ["GET /api/v1/competitive/partners", { cpv: "7221", ccaa: "Madrid", limit: "10" }],
      ["GET /api/v1/competitive/partners", { cpv: "7221", ccaa: "Madrid", limit: "5" }],
    ]);
  });
});
