import { act, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  useDismissRadarTender,
  useRadar,
  useRadarDismissals,
  useRadarDismissedTenders,
  useRadarFollowedTenders,
  useRestoreRadarTender,
} from "@/hooks/use-radar";
import { registrarEvento } from "@/lib/analytics";
import { callUrl } from "@/test/respuesta-api";
import { cuerpos, elegirOrganizacion, montar, org, pedidas, respuesta, servir, SIN_RESPUESTA } from "./entorno";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

const scored = (id_externo: string, score = 60) => ({
  id_externo,
  score,
  titulo: `Licitación ${id_externo}`,
  fecha_limite: "2026-12-01T00:00:00Z",
  tecnologia: "Salesforce",
});

const servirApi = (responder: Parameters<typeof servir>[0]) => servir(responder, [org(7), org(8)]);

beforeEach(() => elegirOrganizacion(7));

describe("useRadar", () => {
  it.each([
    ["sin tecnología", null, ""],
    // Filtrar en cliente el top-24 ya cortado dejaba vacía la bandeja de una tecnología con licitaciones vivas.
    ["con tecnología la manda al backend", "Salesforce", "&tecnologia=Salesforce"],
  ])(
    "%s pide el top-24 de mercado sin lo descartado ni lo que ya es oportunidad y respeta su orden y sus campos",
    async (_caso, tec, query) => {
      const opportunities = [scored("PRIMERA", 20), scored("SEGUNDA", 91)];
      const fetchMock = servirApi(() => ({ opportunities }));

      const { result } = montar(() => useRadar(tec));
      await waitFor(() => expect(result.current.data?.items).toEqual(opportunities));

      expect(pedidas(fetchMock).filter((p) => !p.includes("/organizations"))).toEqual([
        `GET /api/v1/analytics/scoring?limit=24&exclude_dismissed=true&exclude_con_oportunidad=true${query}&organization_id=7`,
      ]);
    },
  );

  it("CU-10: con lo que ya es oportunidad es otra consulta, y no se pide hasta que hace falta", async () => {
    const fetchMock = servirApi((url) => ({
      opportunities: url.includes("exclude_con_oportunidad") ? [scored("LIBRE")] : [scored("LIBRE"), scored("ABIERTA")],
    }));
    const { result, rerender } = montar(
      (enabled: boolean) => ({
        bandeja: useRadar(),
        todas: useRadar(null, false, false, { conOportunidad: true, enabled }),
      }),
      { initialProps: false },
    );
    await waitFor(() => expect(result.current.bandeja.data?.items).toHaveLength(1));
    const rankings = () => pedidas(fetchMock).filter((p) => p.includes("/scoring"));
    expect(rankings()).toHaveLength(1);

    rerender(true);
    await waitFor(() => expect(result.current.todas.data?.items).toHaveLength(2));
    expect(rankings()[1]).toBe("GET /api/v1/analytics/scoring?limit=24&exclude_dismissed=true&organization_id=7");
    expect(result.current.bandeja.data?.items).toHaveLength(1);
  });

  it("«De mis alertas» lo filtra el backend y pide más filas que el ranking", async () => {
    const fetchMock = servirApi(() => ({ opportunities: [scored("A")], reglas_activas: 1 }));

    const { result } = montar(() => useRadar(null, false, true));
    await waitFor(() => expect(result.current.data).toMatchObject({ items: [scored("A")], reglasActivas: 1 }));

    expect(pedidas(fetchMock).filter((p) => !p.includes("/organizations"))).toEqual([
      "GET /api/v1/analytics/scoring?limit=100&exclude_dismissed=true&exclude_con_oportunidad=true&de_mis_alertas=true&organization_id=7",
    ]);
  });

  it("con una API que aún no conoce «De mis alertas» da error, no el mercado entero", async () => {
    servirApi(() => ({ opportunities: [scored("DEL-MERCADO")] }));

    const { result } = montar(() => useRadar(null, false, true));
    await waitFor(() => expect(result.current.error).toBeTruthy());

    expect(result.current.data).toBeUndefined();
  });

  it("CU-17: «Para ti» lo filtra el backend, y dice si el perfil tenía con qué elegir", async () => {
    const fetchMock = servirApi(() => ({ opportunities: [scored("A")], terminos_perfil: 3 }));

    const { result } = montar(() => useRadar(null, false, false, { paraTi: true }));
    await waitFor(() => expect(result.current.data).toMatchObject({ items: [scored("A")], terminosPerfil: 3 }));

    expect(pedidas(fetchMock, "/scoring")).toEqual([
      "GET /api/v1/analytics/scoring?limit=24&exclude_dismissed=true&exclude_con_oportunidad=true&para_ti=true&organization_id=7",
    ]);
  });

  it("si no se pudo leer el perfil, «Para ti» da error, no una lista vacía ni el mercado entero", async () => {
    servirApi(() => ({ opportunities: [], terminos_perfil: null }));

    const { result } = montar(() => useRadar(null, false, false, { paraTi: true }));
    await waitFor(() => expect(result.current.error).toBeTruthy());

    expect(result.current.data).toBeUndefined();
  });

  it("aborta la petición si nadie la espera ya", async () => {
    const fetchMock = servirApi(() => SIN_RESPUESTA);
    const ranking = () => fetchMock.mock.calls.find((call) => callUrl(call).includes("/scoring"))?.[0] as Request;

    const { unmount } = montar(() => useRadar());
    await waitFor(() => expect(ranking()).toBeDefined());
    expect(ranking().signal.aborted).toBe(false);

    unmount();
    await waitFor(() => expect(ranking().signal.aborted).toBe(true));
  });
});

it.each([
  ["Siguiendo", useRadarFollowedTenders],
  ["Descartadas", useRadarDismissedTenders],
])("«%s» puntúa con la tecnología del ámbito, como el ranking y la ficha de al lado", async (_nombre, useSegmento) => {
  const fetchMock = servirApi(() => ({ opportunities: [scored("GLOBAL")] }));
  const { result } = montar(() => useSegmento(["GLOBAL"], true, "SAP"));
  await waitFor(() => expect(result.current.items).toHaveLength(1));
  expect(pedidas(fetchMock, "/scoring")).toEqual([expect.stringContaining("ids=GLOBAL&tecnologia=SAP")]);
});

describe("datos previos mientras llega la respuesta nueva", () => {
  /** La API contesta a la primera consulta; tras `callar()`, las siguientes quedan pendientes. */
  function servirUnaVez() {
    let contesta = true;
    servirApi(() => (contesta ? { opportunities: [scored("GLOBAL")] } : SIN_RESPUESTA));
    return { callar: () => void (contesta = false) };
  }

  it("cambiar la tecnología conserva el ranking anterior en vez de volver al esqueleto", async () => {
    let liberar = () => {};
    servirApi((url) =>
      url.includes("tecnologia=")
        ? new Promise((resolve) => (liberar = () => resolve({ opportunities: [scored("FILTRADA")] })))
        : { opportunities: [scored("GLOBAL")] },
    );
    const { result, rerender } = montar(useRadar, { initialProps: null as string | null });
    const primera = () => result.current.data?.items[0].id_externo;
    await waitFor(() => expect(primera()).toBe("GLOBAL"));

    rerender("SAP");
    expect(result.current.isLoading).toBe(false);
    expect(primera()).toBe("GLOBAL");

    await act(async () => liberar());
    await waitFor(() => expect(primera()).toBe("FILTRADA"));
  });

  it.each([
    ["seguir otra licitación conserva las seguidas", useRadarFollowedTenders, ["GLOBAL"], ["GLOBAL", "B"], ["GLOBAL"]],
    ["restaurar una descartada la quita en el acto", useRadarDismissedTenders, ["GLOBAL", "B"], ["B"], []],
    // Con la lista vacía la consulta no se lanza: el dato previo quedaría pintado para siempre.
    ["restaurar la última descartada vacía el segmento", useRadarDismissedTenders, ["GLOBAL"], [], []],
  ])("%s, sin pasar por el esqueleto", async (_caso, useSegmento, antes, despues, visibles) => {
    const api = servirUnaVez();
    const { result, rerender } = montar((ids: string[]) => useSegmento(ids, true), { initialProps: antes });
    await waitFor(() => expect(result.current.items).toHaveLength(1));

    api.callar();
    rerender(despues);

    expect(result.current.isLoading).toBe(false);
    expect(result.current.items.map((item) => item.id_externo)).toEqual(visibles);
  });

  it.each([
    ["«De mis alertas»", (puesto: boolean) => useRadar(null, false, puesto)],
    ["«Para ti»", (puesto: boolean) => useRadar(null, false, false, { paraTi: puesto })],
  ])("al poner %s no enseña mientras tanto lo que no pasa ese filtro", async (_filtro, usar) => {
    const api = servirUnaVez();
    const { result, rerender } = montar(usar, { initialProps: false });
    await waitFor(() => expect(result.current.data?.items).toHaveLength(1));

    api.callar();
    rerender(true);

    expect(result.current).toMatchObject({ isLoading: true, data: undefined });
  });

  it("no conserva lo de otra organización, ni el ranking ni las seguidas", async () => {
    const api = servirUnaVez();
    const { result } = montar(() => ({ ranking: useRadar(), seguidas: useRadarFollowedTenders(["GLOBAL"], true) }));
    await waitFor(() => expect(result.current.ranking.data?.items).toHaveLength(1));
    await waitFor(() => expect(result.current.seguidas.items).toHaveLength(1));

    api.callar();
    act(() => elegirOrganizacion(8));

    expect(result.current.ranking).toMatchObject({ isLoading: true, data: undefined });
    expect(result.current.seguidas).toMatchObject({ isLoading: true, items: [] });
  });
});

describe("descarte server-side", () => {
  it("lee los descartes persistidos, y descartar manda el score y la banda y mide tras la respuesta", async () => {
    const fetchMock = servirApi(() => ({ ids: ["YA-DESCARTADA"] }));
    const { result } = montar(() => ({ lista: useRadarDismissals(), dismiss: useDismissRadarTender() }));
    await waitFor(() => expect(result.current.lista.data).toEqual(["YA-DESCARTADA"]));

    await act(() => result.current.dismiss.mutateAsync({ idExterno: "NUEVA", score: 82, banda: "Caliente", dias: 30 }));

    expect(pedidas(fetchMock, "POST")).toEqual(["POST /api/v1/radar/dismissals"]);
    // El score y la banda no se pueden reconstruir después: sin ellos no se sabe si el Radar prioriza bien.
    // Un descarte no caduca: con días, el servidor responde 422.
    expect(cuerpos(fetchMock, "POST")).toMatchObject([
      { id_externo: "NUEVA", organization_id: 7, score: 82, banda: "Caliente", dias: null },
    ]);
    expect(registrarEvento).toHaveBeenCalledWith("radar_triaje", { accion: "descartar" });
  });

  it("descartar refleja la señal al momento y la devuelve si el servidor falla", async () => {
    let responder: (respuesta: Response) => void = () => {};
    let listados = 0;
    servirApi((_url, metodo) => {
      if (metodo === "POST") return new Promise((resolve) => (responder = resolve));
      // La relectura de después no contesta: si lo hiciera, taparía que el hook no deshiciera su propio cambio.
      return listados++ === 0 ? { ids: [] } : SIN_RESPUESTA;
    });
    const { result } = montar(() => ({ lista: useRadarDismissals(), dismiss: useDismissRadarTender() }));
    await waitFor(() => expect(result.current.lista.data).toEqual([]));

    act(() => result.current.dismiss.mutate({ idExterno: "NUEVA" }));
    // El POST sigue en vuelo.
    await waitFor(() => expect(result.current.lista.data).toEqual(["NUEVA"]));
    expect(result.current.dismiss.isPending).toBe(true);

    await act(async () => responder(respuesta(500, { detail: "boom" })));
    await waitFor(() => expect(result.current.dismiss.isError).toBe(true));
    expect(result.current.lista.data).toEqual([]);
    // Un descarte que no ocurrió no se cuenta.
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("el triaje dice si se leyó la explicación del score, sin mandarlo al servidor", async () => {
    const fetchMock = servirApi(() => ({ ids: [] }));
    const { result } = montar(() => useDismissRadarTender());

    await act(() =>
      result.current.mutateAsync({ idExterno: "LEIDA", accion: "silenciar", dias: 30, explicacionAbierta: true }),
    );

    expect(cuerpos(fetchMock, "POST")).toHaveLength(1);
    expect(cuerpos(fetchMock, "POST")[0]).not.toHaveProperty("explicacionAbierta");
    expect(registrarEvento).toHaveBeenCalledWith("radar_triaje", { accion: "silenciar", explicacion_abierta: "si" });
  });

  it("deshacer hace DELETE sobre el id descartado", async () => {
    const fetchMock = servirApi(() => ({ ids: [] }));
    const { result } = montar(() => useRestoreRadarTender());

    await act(() => result.current.mutateAsync("DESCARTADA"));

    expect(pedidas(fetchMock, "DELETE")).toEqual(["DELETE /api/v1/radar/dismissals/DESCARTADA?organization_id=7"]);
    expect(registrarEvento).toHaveBeenCalledWith("radar_triaje", { accion: "recuperar" });
  });

  it("deshacer tras cambiar de equipo borra el descarte donde se hizo, y para todos si fue de equipo", async () => {
    // El aviso con «Deshacer» sigue en pantalla después de cambiar de organización.
    const fetchMock = servirApi(() => ({ ids: [] }));
    const { result } = montar(() => useRestoreRadarTender());
    const deshacer = result.current.mutateAsync;

    act(() => elegirOrganizacion(8));
    await act(() => deshacer({ idExterno: "PA-S 2026/58", equipo: true }));

    expect(pedidas(fetchMock, "DELETE")).toEqual([
      "DELETE /api/v1/radar/dismissals/PA-S%202026%2F58?organization_id=7&equipo=true",
    ]);
  });
});
