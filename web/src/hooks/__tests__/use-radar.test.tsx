import * as React from "react";
import { describe, expect, it, vi, afterEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import {
  useDismissRadarTender,
  useRadar,
  useRadarDismissals,
  useRadarDismissedTenders,
  useRadarFollowedTenders,
  useRestoreRadarTender,
} from "@/hooks/use-radar";
import { callMethod, callUrl, jsonResponse } from "./fetch-call";
import { registrarEvento } from "@/lib/analytics";

// La organización activa se puede cambiar a mitad de test (ver «datos previos»).
const { organizacionRef } = vi.hoisted(() => ({
  organizacionRef: { current: 7 as number | null | undefined },
}));

// La telemetría se dobla entera: aquí se fija *qué* evento sale del triaje, no
// que la librería de Vercel funcione.
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));
vi.mock("@/hooks/use-organization", () => ({
  // Réplica de la real: `undefined` es «todavía no se sabe»; `null`, «no hay
  // ninguna», que sí es una respuesta y deja pasar la consulta.
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => organizacionRef.current,
}));

/**
 * El Radar consume `GET /analytics/scoring?limit=24` como fuente única: es el
 * top-24 por potencial comercial de todo el corpus abierto. Antes pedía el
 * listado por fecha y le alineaba el score por id, así que mostraba "las 24
 * abiertas más recientes reordenadas" mientras la UI prometía priorización de
 * mercado — el orden era lo fabricado, no el número.
 */
const scored = (id: string, score: number, tecnologia = "SAP") => ({
  id_externo: id,
  titulo: `Licitación ${id}`,
  organo_contratacion: "Ayuntamiento",
  importe: 120000,
  fecha_limite: "2026-12-01T00:00:00Z",
  fecha_publicacion: "2026-07-01T00:00:00Z",
  ccaa: "MAD",
  cpv: "72000000",
  tecnologia,
  ml_tech_principal: null,
  score,
  band: score >= 75 ? "Caliente" : "Tibia",
  risk_flags: [],
  desglose: {},
});

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

/**
 * Un solo `QueryClient` para todo el test: el `wrapper` de arriba crea uno
 * por render, y con `rerender` cada render empezaría con la caché vacía.
 */
function wrapperEstable() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return function ConClienteEstable({ children }: { children: React.ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  };
}

function stubApi(options: {
  opportunities?: ReturnType<typeof scored>[];
  dismissals?: string[];
  reglasActivas?: number;
}) {
  const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const body = callUrl(call).includes("/radar/dismissals")
      ? { ids: options.dismissals ?? [] }
      : { opportunities: options.opportunities ?? [], reglas_activas: options.reglasActivas };
    return Promise.resolve(jsonResponse(body));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** URLs pedidas, en el orden en que se pidieron. */
function urls(fetchMock: ReturnType<typeof stubApi>): string[] {
  return fetchMock.mock.calls.map((call) => callUrl(call));
}

function scoringUrl(fetchMock: ReturnType<typeof stubApi>): string | undefined {
  return urls(fetchMock).find((url) => url.includes("/analytics/scoring"));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(registrarEvento).mockClear();
  organizacionRef.current = 7;
});

describe("useRadar", () => {
  it("sin filtros pide solo el ranking de mercado: 24 filas y sin las descartadas", async () => {
    const fetchMock = stubApi({ opportunities: [scored("A", 87)] });

    const { result } = renderHook(() => useRadar(), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());

    // Una sola petición: el ranking, no el listado por fecha.
    expect(urls(fetchMock)).toHaveLength(1);
    const url = new URL(urls(fetchMock)[0], "http://localhost");
    expect(url.pathname).toBe("/api/v1/analytics/scoring");
    // La query completa: así también falla si aparece una `tecnologia` vacía.
    expect(Object.fromEntries(url.searchParams)).toEqual({
      // Las filas que la página promete.
      limit: "24",
      // Excluirlas en cliente sobre el top-24 ya cortado dejaba la bandeja vacía
      // a quien triaba las 24: las descartadas seguían ocupando su plaza en el
      // corte y no entraba nada detrás. El backend las quita antes de ordenar.
      exclude_dismissed: "true",
      organization_id: "7",
    });
  });

  it("respeta el orden que devuelve el backend sin reordenar en cliente", async () => {
    // La puntuación y el orden se calculan en servidor (ADR-014): aquí no se
    // deriva ninguna dimensión.
    stubApi({ opportunities: [scored("PRIMERA", 91), scored("SEGUNDA", 20)] });

    const { result } = renderHook(() => useRadar(), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());

    expect(result.current.data!.items.map((item) => item.id_externo)).toEqual(["PRIMERA", "SEGUNDA"]);
  });

  it("trae el plazo y la tecnología que la tarjeta pinta", async () => {
    // Sin estos dos campos en `ScoredOpportunity` el Radar no podía usar este
    // endpoint como fuente: era el bloqueo que dejaba la lista a medias.
    stubApi({ opportunities: [scored("A", 60, "Salesforce")] });

    const { result } = renderHook(() => useRadar(), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());

    expect(result.current.data!.items[0].fecha_limite).toBe("2026-12-01T00:00:00Z");
    expect(result.current.data!.items[0].tecnologia).toBe("Salesforce");
  });

  it("manda la tecnología al backend en vez de filtrar el top-24 recibido", async () => {
    // Filtrando en cliente, el top-24 se calcula sobre el corpus entero y luego
    // se recorta: con 13 licitaciones SAP vivas entre 1.643, la bandeja de SAP
    // salía vacía aunque esas 13 existieran. El filtro tiene que acotar el
    // universo antes de ordenar y cortar (ADR-014, invariante 1).
    const fetchMock = stubApi({ opportunities: [scored("SF", 70, "Salesforce")] });

    const { result } = renderHook(() => useRadar("Salesforce"), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());

    expect(scoringUrl(fetchMock)).toContain("tecnologia=Salesforce");
    expect(result.current.data!.items.map((item) => item.id_externo)).toEqual(["SF"]);
  });

  it("«De mis alertas» lo filtra el backend y pide más filas que el ranking", async () => {
    const fetchMock = stubApi({ opportunities: [scored("A", 50)], reglasActivas: 1 });

    const { result } = renderHook(() => useRadar(null, false, true), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());

    expect(scoringUrl(fetchMock)).toContain("de_mis_alertas=true");
    expect(scoringUrl(fetchMock)).toContain("limit=100");
  });

  it("con una API que aún no conoce «De mis alertas» da error, no el mercado entero", async () => {
    stubApi({ opportunities: [scored("DEL-MERCADO", 50)] });

    const { result } = renderHook(() => useRadar(null, false, true), { wrapper });
    await waitFor(() => expect(result.current.error).toBeTruthy());

    expect(result.current.data).toBeUndefined();
  });

  it("pasa el signal: la petición se aborta si nadie la espera ya", async () => {
    // Un ranking sobre todo el corpus abierto que ya no se va a pintar no debe
    // seguir ocupando la API.
    const pedidas: Request[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((request: Request) => {
        pedidas.push(request);
        return new Promise(() => {});
      }),
    );

    const { unmount } = renderHook(() => useRadar(), { wrapper });
    await waitFor(() => expect(pedidas).toHaveLength(1));
    expect(pedidas[0].signal.aborted).toBe(false);

    unmount();
    await waitFor(() => expect(pedidas[0].signal.aborted).toBe(true));
  });
});

describe("useRadar — datos previos al cambiar un filtro", () => {
  /** Ranking por tecnología; la de `pendiente` no contesta hasta que se libere. */
  function stubPorTecnologia(pendiente: string) {
    let liberar: () => void = () => {};
    const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
      const url = callUrl(call);
      const respuesta = () =>
        jsonResponse({ opportunities: [scored(url.includes("tecnologia=") ? "FILTRADA" : "GLOBAL", 60)] });
      if (url.includes(`tecnologia=${pendiente}`)) {
        return new Promise((resolve) => {
          liberar = () => resolve(respuesta());
        });
      }
      return Promise.resolve(respuesta());
    });
    vi.stubGlobal("fetch", fetchMock);
    return { liberar: () => liberar() };
  }

  it("cambiar la tecnología conserva el ranking anterior en vez de volver al esqueleto", async () => {
    const api = stubPorTecnologia("SAP");
    const { result, rerender } = renderHook(({ tecnologia }) => useRadar(tecnologia), {
      wrapper: wrapperEstable(),
      initialProps: { tecnologia: null as string | null },
    });
    await waitFor(() => expect(result.current.data?.items[0].id_externo).toBe("GLOBAL"));

    rerender({ tecnologia: "SAP" });
    // Mientras llega el nuevo, la bandeja sigue con el anterior: sin esqueleto.
    expect(result.current.isLoading).toBe(false);
    expect(result.current.data?.items[0].id_externo).toBe("GLOBAL");

    api.liberar();
    await waitFor(() => expect(result.current.data?.items[0].id_externo).toBe("FILTRADA"));
  });

  it("al poner «De mis alertas» no enseña mientras tanto lo que ninguna regla encontró", async () => {
    stubPorTecnologia("ninguna");
    const { result, rerender } = renderHook(({ alertas }) => useRadar(null, false, alertas), {
      wrapper: wrapperEstable(),
      initialProps: { alertas: false },
    });
    await waitFor(() => expect(result.current.data).toBeDefined());

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => new Promise(() => {})),
    );
    rerender({ alertas: true });

    expect(result.current.isLoading).toBe(true);
    expect(result.current.data).toBeUndefined();
  });

  it("no conserva el ranking de otra organización", async () => {
    // El de otro equipo no es «el dato de antes»: pintarlo bajo éste mentiría.
    stubPorTecnologia("ninguna");
    const { result, rerender } = renderHook(() => useRadar(), { wrapper: wrapperEstable() });
    await waitFor(() => expect(result.current.data).toBeDefined());

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => new Promise(() => {})),
    );
    organizacionRef.current = 8;
    rerender();

    expect(result.current.isLoading).toBe(true);
    expect(result.current.data).toBeUndefined();
  });

  it("seguir otra licitación conserva el segmento de seguidas en vez de volver al esqueleto", async () => {
    // Seguir cambia los ids y con ellos la clave; la organización va en la
    // posición 2 de `radarKeys.porIds`. Comparando otra posición nunca
    // coincidía y el segmento parpadeaba a esqueleto en cada gesto.
    stubPorTecnologia("ninguna");
    const { result, rerender } = renderHook(({ ids }) => useRadarFollowedTenders(ids, true), {
      wrapper: wrapperEstable(),
      initialProps: { ids: ["GLOBAL"] },
    });
    await waitFor(() => expect(result.current.items).toHaveLength(1));

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => new Promise(() => {})),
    );
    rerender({ ids: ["GLOBAL", "B"] });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.items).toHaveLength(1);
  });

  it("restaurar una descartada la quita del segmento sin esperar a la nueva respuesta", async () => {
    // El dato previo se conserva, pero sin la que ya no está en la lista.
    stubPorTecnologia("ninguna");
    const { result, rerender } = renderHook(({ ids }) => useRadarDismissedTenders(ids, true), {
      wrapper: wrapperEstable(),
      initialProps: { ids: ["GLOBAL", "B"] },
    });
    await waitFor(() => expect(result.current.items).toHaveLength(1));
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => new Promise(() => {})),
    );
    rerender({ ids: ["B"] });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.items).toEqual([]);
  });

  it("restaurar la última descartada vacía el segmento", async () => {
    // Con la lista vacía la consulta no se lanza: el dato previo quedaría
    // pintado para siempre con el contador a 0.
    stubPorTecnologia("ninguna");
    const { result, rerender } = renderHook(({ ids }) => useRadarDismissedTenders(ids, true), {
      wrapper: wrapperEstable(),
      initialProps: { ids: ["GLOBAL"] },
    });
    await waitFor(() => expect(result.current.items).toHaveLength(1));

    rerender({ ids: [] });

    expect(result.current.isLoading).toBe(false);
    expect(result.current.items).toEqual([]);
  });

  it("no conserva las seguidas de otra organización", async () => {
    stubPorTecnologia("ninguna");
    const { result, rerender } = renderHook(() => useRadarFollowedTenders(["GLOBAL"], true), {
      wrapper: wrapperEstable(),
    });
    await waitFor(() => expect(result.current.items).toHaveLength(1));

    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() => new Promise(() => {})),
    );
    organizacionRef.current = 8;
    rerender();

    expect(result.current.isLoading).toBe(true);
    expect(result.current.items).toEqual([]);
  });
});

describe("descarte server-side", () => {
  it("lee los descartes persistidos del usuario", async () => {
    // Antes vivían en `React.useState`: el usuario triaba 24 señales,
    // recargaba y volvían las 24.
    stubApi({ dismissals: ["YA-DESCARTADA"] });

    const { result } = renderHook(() => useRadarDismissals(), { wrapper });
    await waitFor(() => expect(result.current.data).toEqual(["YA-DESCARTADA"]));
  });

  it("descartar refleja la señal al momento y la devuelve si el servidor falla", async () => {
    let responder: (respuesta: Response) => void = () => {};
    let listados = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((...call: unknown[]) => {
        if (callMethod(call) === "POST") return new Promise((resolve) => (responder = resolve));
        // La relectura de después no contesta: si lo hiciera, taparía que el
        // hook no deshiciera su propio cambio.
        return listados++ === 0 ? Promise.resolve(jsonResponse({ ids: [] })) : new Promise(() => {});
      }),
    );

    const { result } = renderHook(() => ({ list: useRadarDismissals(), dismiss: useDismissRadarTender() }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.list.data).toEqual([]));

    act(() => result.current.dismiss.mutate({ idExterno: "NUEVA" }));
    // El POST sigue en vuelo.
    await waitFor(() => expect(result.current.list.data).toEqual(["NUEVA"]));
    expect(result.current.dismiss.isPending).toBe(true);

    await act(async () => responder(jsonResponse({ detail: "boom" }, 500)));
    await waitFor(() => expect(result.current.dismiss.isError).toBe(true));
    expect(result.current.list.data).toEqual([]);
    // Un descarte que no ocurrió no se cuenta.
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("descartar manda el score que se veía y no manda días", async () => {
    const fetchMock = stubApi({ dismissals: [] });

    const { result } = renderHook(() => useDismissRadarTender(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({
        idExterno: "NUEVA",
        score: 82,
        banda: "Caliente",
        dias: 30,
      });
    });

    const posted = fetchMock.mock.calls.find(
      (call) => callUrl(call).includes("/radar/dismissals") && callMethod(call) === "POST",
    );
    expect(posted).toBeDefined();
    // El score y la banda viajan con el descarte porque no se pueden
    // reconstruir después: sin ellos es imposible saber si el Radar prioriza
    // bien, que es la promesa que vende el producto (revisión v93).
    expect(JSON.parse(String(posted?.[1]?.body))).toMatchObject({
      id_externo: "NUEVA",
      organization_id: 7,
      score: 82,
      banda: "Caliente",
      // Un descarte no caduca: con días, el servidor responde 422.
      dias: null,
    });
    // El evento sale del descarte confirmado por el servidor y no lleva el id
    // de la señal: la pregunta es si el Radar se usa para decidir, no sobre qué.
    expect(registrarEvento).toHaveBeenCalledWith("radar_triaje", { accion: "descartar" });
  });

  it("el triaje dice si se leyó la explicación del score, sin mandarlo al servidor", async () => {
    const fetchMock = stubApi({ dismissals: [] });
    const { result } = renderHook(() => useDismissRadarTender(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({
        idExterno: "LEIDA",
        score: 70,
        banda: "Atractiva",
        accion: "silenciar",
        dias: 30,
        explicacionAbierta: true,
      });
    });

    const posted = fetchMock.mock.calls.find(
      (call) => callUrl(call).includes("/radar/dismissals") && callMethod(call) === "POST",
    );
    expect(JSON.parse(String(posted?.[1]?.body))).not.toHaveProperty("explicacionAbierta");
    expect(registrarEvento).toHaveBeenCalledWith("radar_triaje", {
      accion: "silenciar",
      explicacion_abierta: "si",
    });
  });

  it("deshacer hace DELETE sobre el id descartado", async () => {
    const fetchMock = stubApi({ dismissals: ["DESCARTADA"] });

    const { result } = renderHook(() => useRestoreRadarTender(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync("DESCARTADA");
    });

    const deleted = fetchMock.mock.calls.find((call) => callMethod(call) === "DELETE");
    expect(deleted).toBeDefined();
    expect(callUrl(deleted!)).toContain("DESCARTADA?organization_id=7");
    expect(registrarEvento).toHaveBeenCalledWith("radar_triaje", { accion: "recuperar" });
  });

  it("deshacer tras cambiar de equipo borra el descarte donde se hizo, y para todos si fue de equipo", async () => {
    // El aviso con «Deshacer» sigue en pantalla después de cambiar de organización.
    organizacionRef.current = 2;
    const fetchMock = stubApi({ dismissals: [] });
    const { result, rerender } = renderHook(() => useRestoreRadarTender(), { wrapper: wrapperEstable() });
    const deshacer = result.current.mutateAsync;

    organizacionRef.current = 3;
    rerender();
    await act(async () => {
      await deshacer({ idExterno: "PA-S 2026/58", equipo: true });
    });

    const borrados = fetchMock.mock.calls.filter((call) => callMethod(call) === "DELETE");
    expect(borrados.map(callUrl)).toEqual(["/api/v1/radar/dismissals/PA-S%202026%2F58?organization_id=2&equipo=true"]);
  });
});
