import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { partida, pedidas, servir } from "@/hooks/__tests__/entorno";
import { conAmbito } from "@/test/con-ambito";
import { useCierres } from "../use-cierres";

type Ventana = Parameters<typeof useCierres>[0];

function montar(ventana: Ventana, { ambito = "", enabled = true } = {}) {
  const fetchMock = servir(() => ({ items: [] }));
  const vista = renderHook((encendido: boolean) => useCierres(ventana, encendido), {
    wrapper: conAmbito(ambito),
    initialProps: enabled,
  });
  return { ...vista, peticiones: () => pedidas(fetchMock).map(partida) };
}

describe("useCierres", () => {
  it("pide las abiertas del ámbito que cierran entre los dos días, las de más importe primero", async () => {
    const { result, peticiones } = montar(
      { desde: "2027-01-08", hasta: "2027-01-12", limite: 3 },
      { ambito: "?tecnologia=SAP&ccaa=Galicia,Madrid&importe_min=5000" },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(peticiones()).toEqual([
      [
        "GET /api/v1/licitaciones/cursor",
        {
          tecnologia: "SAP",
          ccaa: "Galicia,Madrid",
          importe_min: "5000",
          solo_abiertas: "true",
          cierre_desde: "2027-01-08",
          cierre_hasta: "2027-01-12",
          sort: "-importe",
          limit: "3",
        },
      ],
    ]);
  });

  it("sin último día no pone tope a la ventana", async () => {
    const { result, peticiones } = montar({ desde: "2026-12-31", limite: 12 });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(peticiones()).toEqual([
      [
        "GET /api/v1/licitaciones/cursor",
        { solo_abiertas: "true", cierre_desde: "2026-12-31", sort: "-importe", limit: "12" },
      ],
    ]);
  });

  it("apagado no pide nada, y al encenderlo sí", async () => {
    const { result, rerender, peticiones } = montar({ desde: "2026-12-31", limite: 12 }, { enabled: false });
    expect(result.current.fetchStatus).toBe("idle");
    expect(peticiones()).toEqual([]);

    rerender(true);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(peticiones()).toHaveLength(1);
  });
});
