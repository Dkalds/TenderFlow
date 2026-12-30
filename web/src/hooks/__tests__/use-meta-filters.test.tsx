import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { type MetaFilters, useMetaFilters } from "@/hooks/use-meta-filters";
import { metaKeys } from "@/lib/query-keys";
import { limpiar, montar, pedidas, servir } from "./entorno";

const CATALOGOS: MetaFilters = {
  estado: ["PUB", "ADJ"],
  ccaa: ["MD", "CT"],
  tecnologia: ["SAP", "MICROSOFT"],
  cpv: ["72000000"],
};

afterEach(limpiar);

describe("useMetaFilters", () => {
  it("pide los catálogos a /meta/filters y los guarda enteros en la clave que comparten sus proyecciones", async () => {
    const fetchMock = servir(() => CATALOGOS);

    const { client, result } = montar(() => useMetaFilters());
    await waitFor(() => expect(result.current.data).toEqual(CATALOGOS));

    expect(pedidas(fetchMock)).toEqual(["GET /api/v1/meta/filters"]);
    expect(client.getQueryData(metaKeys.filters)).toEqual(CATALOGOS);
  });

  it("no pide nada cuando llega deshabilitado", () => {
    const fetchMock = servir(() => CATALOGOS);

    const { result } = montar(() => useMetaFilters(false));

    expect(result.current.fetchStatus).toBe("idle");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
