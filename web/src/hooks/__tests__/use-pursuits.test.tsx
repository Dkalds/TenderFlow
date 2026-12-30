import * as React from "react";
import { describe, expect, it, vi, afterEach } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import {
  pursuitKeys,
  useCreatePursuit,
  useMoverPursuit,
  usePipelineAgenda,
  usePursuit,
  usePursuits,
  useUpdatePursuit,
} from "@/hooks/use-pursuits";
import { useOrganizationStore } from "@/hooks/use-organization";
import { callMethod, callUrl, jsonResponse } from "./fetch-call";
import { primeraVez, registrarEvento } from "@/lib/analytics";
import { fichaKeys } from "@/lib/query-keys";

// Telemetría doblada: lo que se fija es qué evento sale de cada mutación.
vi.mock("@/lib/analytics", () => ({
  registrarEvento: vi.fn(),
  primeraVez: vi.fn(() => "si"),
}));

const pursuit = {
  id: 1,
  organization_id: 1,
  licitacion_id: "lic-1",
  tender_title: "Servicio TI",
  tender_deadline: null,
  responsible_user_id: null,
  responsible_name: null,
  status: "identified",
  decision: "pending",
  decision_reason: null,
  offer_price_eur: null,
  outcome: "pending",
  awarded_amount_eur: null,
  outcome_reason: null,
  identified_at: "2026-07-30T10:00:00Z",
  decision_at: null,
  submitted_at: null,
  closed_at: null,
  created_at: "2026-07-30T10:00:00Z",
  updated_at: "2026-07-30T10:00:00Z",
  version: 1,
} as const;

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

afterEach(() => {
  // También la organización por defecto recordada: si se quedara de un test a
  // otro, los que comprueban que se espera a `/organizations` no esperarían. Y
  // desmontando antes: un hook aún montado la apuntaría otra vez al recibir su
  // `/organizations` después de la limpieza.
  cleanup();
  useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
  vi.unstubAllGlobals();
  vi.mocked(registrarEvento).mockClear();
  vi.mocked(primeraVez).mockClear();
});

describe("pursuit hooks", () => {
  it("loads a filtered opportunity list through the product contract", async () => {
    const fetchMock = vi
      .fn()
      .mockImplementation((...call: unknown[]) =>
        Promise.resolve(
          jsonResponse(
            callUrl(call).includes("/organizations")
              ? [{ id: 1, name: "Equipo", is_personal: true, role: "owner", created_at: "2026-07-30T10:00:00Z" }]
              : { items: [pursuit], total: 1 },
          ),
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => usePursuits({ status: "identified" }), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data?.items?.[0].id).toBe(1);
    expect(fetchMock.mock.calls.some((call) => callUrl(call).includes("status=identified"))).toBe(true);
    expect(fetchMock.mock.calls.some((call) => callUrl(call).includes("organization_id=1"))).toBe(true);
  });

  it("creates an opportunity with the selected tender id", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 1 });
    const fetchMock = vi
      .fn()
      .mockImplementation((...call: unknown[]) =>
        Promise.resolve(
          jsonResponse(
            callUrl(call).includes("/organizations")
              ? [{ id: 1, name: "Equipo", is_personal: true, role: "owner", created_at: "2026-07-30T10:00:00Z" }]
              : pursuit,
          ),
        ),
      );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useCreatePursuit(), { wrapper });
    await waitFor(() =>
      expect(fetchMock.mock.calls.some((call) => callUrl(call).includes("/organizations"))).toBe(true),
    );

    await result.current.mutateAsync({ licitacion_id: "lic-1" });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/pursuits",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ licitacion_id: "lic-1", organization_id: 1 }),
      }),
    );
    // Activación. Ni el id del pursuit ni el de la organización entran en el
    // evento: el hecho es "alguien se comprometió", no quién con qué.
    expect(registrarEvento).toHaveBeenCalledWith("pursuit_creado", { primera_vez: "si" });
  });

  it("al abrir, vuelve a preguntar si el pliego se está leyendo", async () => {
    // La ficha desde la que se abre deja `{running: false}` fresco 5 minutos, y
    // el checklist mandaba lanzar la lectura que el alta acababa de encolar.
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(pursuit)),
    );
    const client = new QueryClient();
    client.setQueryData(fichaKeys.estado("lic-1"), { running: false });
    const { result } = renderHook(() => useCreatePursuit(), {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    });

    await result.current.mutateAsync({ licitacion_id: "lic-1" });

    expect(client.getQueryState(fichaKeys.estado("lic-1"))?.isInvalidated).toBe(true);
  });

  it("seeds the detail cache under the key the detail view reads", async () => {
    // `usePursuit` lee `[...detail(id), organizationId]`. Sembrar sin la
    // organización dejaba el dato en una entrada huérfana y el detalle sólo se
    // actualizaba cuando volvía el refetch de la invalidación.
    useOrganizationStore.setState({ activeOrganizationId: 1 });
    const updated = { ...pursuit, status: "qualifying", version: 2 };
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockImplementation((...call: unknown[]) =>
          Promise.resolve(
            jsonResponse(
              callUrl(call).includes("/organizations")
                ? [{ id: 1, name: "Equipo", is_personal: true, role: "owner", created_at: "2026-07-30T10:00:00Z" }]
                : updated,
            ),
          ),
        ),
    );

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const localWrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result } = renderHook(() => useUpdatePursuit(1), { wrapper: localWrapper });
    await waitFor(() => expect(useOrganizationStore.getState().activeOrganizationId).toBe(1));
    await result.current.mutateAsync({ status: "qualifying" });

    expect(client.getQueryData([...pursuitKeys.detail("1"), 1])).toMatchObject({ version: 2 });
    // Sólo cuando el PATCH toca el estado: un cambio de precio no es un avance
    // del workflow y contarlo como tal enmascararía el abandono.
    expect(registrarEvento).toHaveBeenCalledWith("pursuit_estado_cambiado", {
      estado: "qualifying",
    });
  });

  it("no cuenta como avance del pipeline un PATCH que no toca el estado", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 1 });
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockImplementation((...call: unknown[]) =>
          Promise.resolve(
            jsonResponse(
              callUrl(call).includes("/organizations")
                ? [{ id: 1, name: "Equipo", is_personal: true, role: "owner", created_at: "2026-07-30T10:00:00Z" }]
                : { ...pursuit, offer_price_eur: 1000, version: 2 },
            ),
          ),
        ),
    );

    const { result } = renderHook(() => useUpdatePursuit(1), { wrapper });
    await waitFor(() => expect(useOrganizationStore.getState().activeOrganizationId).toBe(1));
    await result.current.mutateAsync({ offer_price_eur: 1000 });

    expect(registrarEvento).not.toHaveBeenCalled();
  });
});

// `usePipelineAgenda` llegó sin un solo test que lo ejecutara: su único
// consumidor (AgendaView) mockea el módulo entero, así que las 10 ramas de su
// queryFn quedaron a 0 y tiraron el piso de cobertura de `src/hooks/**` por
// debajo del 66% que exige web/vitest.config.ts. Estos tests las ejercitan y,
// de paso, fijan el contrato que el hook implementa.

const agenda = {
  items: [],
  kpis: {},
  organization_id: 1,
  pursuits_total: 0,
  pursuits_truncados: false,
  renovaciones_horizonte_meses: 6,
  senales_truncadas: false,
  solo_mios: false,
} as const;

const ORG = {
  id: 1,
  name: "Equipo",
  is_personal: true,
  role: "owner",
  created_at: "2026-07-30T10:00:00Z",
} as const;

function stubApi(organizations: unknown[]) {
  const fetchMock = vi
    .fn()
    .mockImplementation((...call: unknown[]) =>
      Promise.resolve(jsonResponse(callUrl(call).includes("/organizations") ? organizations : agenda)),
    );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function agendaUrls(fetchMock: ReturnType<typeof stubApi>): string[] {
  return fetchMock.mock.calls.map((call) => callUrl(call)).filter((u) => u.includes("/pursuits/agenda"));
}

describe("usePipelineAgenda", () => {
  it("sin organización ni filtros pide la agenda sin query string", async () => {
    // Rama falsa de los cuatro condicionales y del ternario `query ? ... : ""`.
    const fetchMock = stubApi([]);

    const { result } = renderHook(() => usePipelineAgenda({ soloMios: false, tecnologia: null, ccaa: null }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const urls = agendaUrls(fetchMock);
    expect(urls.length).toBeGreaterThan(0);
    expect(urls.every((u) => u === "/api/v1/pursuits/agenda")).toBe(true);
  });

  it("traslada los cuatro filtros al backend en vez de recortar en cliente", async () => {
    // Rama verdadera de los cuatro. Además fija ADR-014: el recorte por
    // tecnología/CCAA/solo_mios lo hace el backend sobre el dataset completo.
    useOrganizationStore.setState({ activeOrganizationId: 1 });
    const fetchMock = stubApi([ORG]);

    const { result } = renderHook(() => usePipelineAgenda({ soloMios: true, tecnologia: "SAP", ccaa: "MAD" }), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const url = agendaUrls(fetchMock).find((u) => u.includes("?"));
    expect(url).toContain("organization_id=1");
    expect(url).toContain("solo_mios=true");
    expect(url).toContain("tecnologia=SAP");
    expect(url).toContain("ccaa=MAD");
  });

  it("cambiar un filtro conserva la agenda anterior mientras llega la nueva", async () => {
    // Sin esto, alternar «sólo mías» o cambiar la tecnología del ámbito
    // devolvía la Agenda al esqueleto en cada cambio.
    useOrganizationStore.setState({ activeOrganizationId: 1 });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((...call: unknown[]) => {
        const url = callUrl(call);
        if (url.includes("/organizations")) return Promise.resolve(jsonResponse([ORG]));
        // La agenda filtrada no contesta: se mira qué se enseña mientras tanto.
        if (url.includes("solo_mios=true")) return new Promise(() => {});
        return Promise.resolve(jsonResponse(agenda));
      }),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const localWrapper = ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );

    const { result, rerender } = renderHook(
      ({ soloMios }) => usePipelineAgenda({ soloMios, tecnologia: null, ccaa: null }),
      { wrapper: localWrapper, initialProps: { soloMios: false } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const anterior = result.current.data;

    rerender({ soloMios: true });
    expect(result.current.isPending).toBe(false);
    expect(result.current.isPlaceholderData).toBe(true);
    expect(result.current.data).toBe(anterior);
  });
});

describe("al cambiar de organización", () => {
  function useAgendaSinFiltros() {
    return usePipelineAgenda({ soloMios: false, tecnologia: null, ccaa: null });
  }

  it.each([
    { nombre: "el listado", useConsulta: usePursuits },
    { nombre: "la agenda", useConsulta: useAgendaSinFiltros },
  ])("$nombre no enseña los datos de la anterior mientras llegan los nuevos", async ({ useConsulta }) => {
    // Los de otro equipo no son «el dato de antes»: pintarlos bajo éste mentiría.
    useOrganizationStore.setState({ activeOrganizationId: 2 });
    const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
      const url = callUrl(call);
      if (url.includes("/organizations")) {
        return Promise.resolve(
          jsonResponse([
            { ...ORG, id: 2 },
            { ...ORG, id: 3 },
          ]),
        );
      }
      if (url.includes("organization_id=3")) return new Promise(() => {});
      return Promise.resolve(jsonResponse({ items: [], total: 0 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    const { result } = renderHook(() => useConsulta(), {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    act(() => useOrganizationStore.setState({ activeOrganizationId: 3 }));
    await waitFor(() =>
      expect(fetchMock.mock.calls.some((call) => callUrl(call).includes("organization_id=3"))).toBe(true),
    );

    expect(result.current.data).toBeUndefined();
    expect(result.current.isPending).toBe(true);
  });
});

describe("organización de las escrituras", () => {
  // Sin `organization_id` la API busca la oportunidad en la personal y responde
  // 404: desde un equipo no se podría guardar nada.
  function stubPatch() {
    useOrganizationStore.setState({ activeOrganizationId: 2 });
    const fetchMock = vi
      .fn()
      .mockImplementation((...call: unknown[]) =>
        Promise.resolve(jsonResponse(callUrl(call).includes("/organizations") ? [{ ...ORG, id: 2 }] : pursuit)),
      );
    vi.stubGlobal("fetch", fetchMock);
    return () => fetchMock.mock.calls.filter((call) => callMethod(call) === "PATCH");
  }

  it("guardar desde la ficha manda la organización activa", async () => {
    const patches = stubPatch();
    const { result } = renderHook(() => useUpdatePursuit(5), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ status: "qualifying" });
    });

    expect(patches().map(callUrl)).toEqual(["/api/v1/pursuits/5?organization_id=2"]);
  });

  it("mover en el tablero manda la organización activa y la versión que se veía", async () => {
    const patches = stubPatch();
    const { result } = renderHook(() => useMoverPursuit(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ id: 5, status: "qualifying", expected_version: 4 });
    });

    expect(patches().map(callUrl)).toEqual(["/api/v1/pursuits/5?organization_id=2"]);
    // `expected_version` evita pisar el cambio que otra persona hizo mientras tanto.
    expect(JSON.parse(String(patches()[0][1]?.body))).toEqual({ status: "qualifying", expected_version: 4 });
  });
});

/**
 * La ficha de una oportunidad es donde preguntar antes de tiempo no se ve como
 * un parpadeo sino como un error.
 *
 * `useActiveOrganizationId` devolvía `null` tanto mientras `/organizations`
 * estaba en vuelo como cuando de verdad no había ninguna, y `usePursuit`
 * lanzaba igual: el `GET /pursuits/{id}` sin `organization_id` hacía que el
 * backend resolviera la organización **personal**, donde el expediente del
 * equipo no está. Respuesta: 404, y el manejador global de queries lo pintaba
 * como «Error al cargar datos — Oportunidad no encontrada» en cada apertura,
 * corregido medio segundo después por la petición buena.
 */
const ORG_PERSONAL = {
  id: 9,
  name: "Personal",
  is_personal: true,
  role: "owner",
  created_at: "2026-07-30T10:00:00Z",
} as const;

const ORG_EQUIPO = {
  id: 21,
  name: "Equipo",
  is_personal: false,
  role: "owner",
  created_at: "2026-07-30T10:00:00Z",
} as const;

/** Dobla al backend real: sin ámbito explícito responde por la personal. */
function stubFicha(organizations: readonly unknown[]) {
  const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const url = callUrl(call);
    if (url.includes("/organizations")) return Promise.resolve(jsonResponse(organizations));
    if (!url.includes("organization_id=")) {
      return Promise.resolve(jsonResponse({ detail: "Oportunidad no encontrada" }, 404));
    }
    return Promise.resolve(jsonResponse(pursuit));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function urlsDeFicha(fetchMock: ReturnType<typeof stubFicha>): string[] {
  return fetchMock.mock.calls.map((call) => callUrl(call)).filter((u) => u.startsWith("/api/v1/pursuits/10"));
}

describe("usePursuit y la organización activa", () => {
  it("no pide la ficha hasta saber contra qué organización preguntar", async () => {
    // `/organizations` devuelve la personal primero: es la que el backend
    // resolvería sola, y la que no tiene este expediente.
    const fetchMock = stubFicha([ORG_PERSONAL, ORG_EQUIPO]);

    const { result } = renderHook(() => usePursuit("10"), { wrapper });

    // Mientras se espera no hay ninguna petición de ficha en vuelo. Es por esto
    // que las pantallas miran `isPending` y no `isLoading`: con la consulta
    // retenida, `isLoading` es false y el detalle caía en su rama de error.
    expect(urlsDeFicha(fetchMock)).toEqual([]);
    expect(result.current.isPending).toBe(true);
    expect(result.current.isLoading).toBe(false);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    // Una sola petición, y con ámbito. Antes eran dos: el 404 y la buena.
    expect(urlsDeFicha(fetchMock)).toEqual(["/api/v1/pursuits/10?organization_id=21"]);
  });

  it("con una organización por defecto ya confirmada no espera a /organizations", async () => {
    // La carga completa ya no paga el viaje de ida y vuelta de `/organizations`
    // antes de pedir la ficha: se adelanta la que confirmó la última vez.
    useOrganizationStore.setState({ ultimaPorDefecto: 21 });
    const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
      const url = callUrl(call);
      if (url.includes("/organizations")) return new Promise(() => {});
      return Promise.resolve(jsonResponse(pursuit));
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => usePursuit("10"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(urlsDeFicha(fetchMock)).toEqual(["/api/v1/pursuits/10?organization_id=21"]);
  });

  it("si la adelantada ya no es la buena, la corrige en cuanto contesta /organizations", async () => {
    // Recordaba el equipo 40, del que a la persona la sacaron: la ficha se pide
    // con la buena (21) en cuanto se sabe cuál es.
    useOrganizationStore.setState({ ultimaPorDefecto: 40 });
    const fetchMock = stubFicha([ORG_PERSONAL, ORG_EQUIPO]);

    const { result } = renderHook(() => usePursuit("10"), { wrapper });
    await waitFor(() => expect(urlsDeFicha(fetchMock)).toContain("/api/v1/pursuits/10?organization_id=21"));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(useOrganizationStore.getState().ultimaPorDefecto).toBe(21);
  });

  it("sin ninguna organización sí pregunta, y deja que el backend resuelva la personal", async () => {
    // El otro estado resuelto: omitir `organization_id` es aquí la respuesta
    // correcta, no un descuido, y la consulta no puede quedarse retenida.
    const fetchMock = vi
      .fn()
      .mockImplementation((...call: unknown[]) =>
        Promise.resolve(jsonResponse(callUrl(call).includes("/organizations") ? [] : pursuit)),
      );
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => usePursuit("10"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(urlsDeFicha(fetchMock)).toEqual(["/api/v1/pursuits/10"]);
  });
});
