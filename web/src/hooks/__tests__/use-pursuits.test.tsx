import { act, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  pursuitKeys,
  useCreatePursuit,
  useExpedientesAbiertos,
  useLicitacionesConPursuit,
  useMoverPursuit,
  usePipelineAgenda,
  usePursuit,
  usePursuits,
  useUpdatePursuit,
} from "@/hooks/use-pursuits";
import { useOrganizationStore } from "@/hooks/use-organization";
import { registrarEvento } from "@/lib/analytics";
import { fichaKeys, organizationKeys, radarKeys } from "@/lib/query-keys";
import { crearQueryClientDePrueba } from "@/test/query-client";
import {
  cuerpos,
  elegirOrganizacion,
  invalidadasPor,
  lanzar,
  montar,
  org,
  pedidas,
  respuesta,
  servir,
  SIN_RESPUESTA,
} from "./entorno";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: vi.fn(() => "si") }));

const pursuit = { id: 1, organization_id: 1, licitacion_id: "lic-1", status: "identified", version: 1 };

describe("listado y mutaciones", () => {
  it("pide el listado filtrado por estado en la organización por defecto", async () => {
    const fetchMock = servir(() => ({ items: [pursuit], total: 1 }), [org(1)]);

    const { result } = montar(() => usePursuits({ status: "identified" }));
    await waitFor(() => expect(result.current.data?.items?.[0].id).toBe(1));

    expect(pedidas(fetchMock, "/pursuits")).toEqual(["GET /api/v1/pursuits?status=identified&organization_id=1"]);
  });

  it("crear manda el expediente y la organización, y mide la activación sin ids", async () => {
    elegirOrganizacion(1);
    const fetchMock = servir(() => pursuit, [org(1)]);
    const { result } = montar(() => useCreatePursuit());

    await result.current.mutateAsync({ licitacion_id: "lic-1" });

    expect(pedidas(fetchMock, "/pursuits")).toEqual(["POST /api/v1/pursuits"]);
    expect(cuerpos(fetchMock, "POST")).toEqual([{ licitacion_id: "lic-1", organization_id: 1 }]);
    expect(registrarEvento).toHaveBeenCalledWith("pursuit_creado", { primera_vez: "si" });
  });

  it("el que se abre desde cualquier botón consta mientras se pide y después; el que falla, no", async () => {
    let responder = (_: unknown) => {};
    const altas = [new Promise((resolver) => (responder = resolver)), respuesta(403, { detail: "no" })];
    servir(() => altas.shift(), [org(1)]);
    const { result } = montar(() => ({ alta: useCreatePursuit(), abiertos: useExpedientesAbiertos() }));

    act(() => result.current.alta.mutate({ licitacion_id: "lic-1" }));
    await waitFor(() => expect(result.current.abiertos).toEqual(["lic-1"]));
    await act(async () => responder(pursuit));
    await waitFor(() => expect(result.current.alta.isSuccess).toBe(true));
    expect(result.current.abiertos).toEqual(["lic-1"]);

    act(() => result.current.alta.mutate({ licitacion_id: "lic-2" }));
    await waitFor(() => expect(result.current.alta.isError).toBe(true));
    expect(result.current.abiertos).toEqual(["lic-1"]);
  });

  it("al abrir, vuelve a preguntar si el pliego de ese expediente se está leyendo", async () => {
    // La ficha desde la que se abre deja `{running: false}` fresco 5 minutos, y el
    // checklist mandaba lanzar la lectura que el alta acababa de encolar.
    servir(() => pursuit, [org(1)]);
    const { client, result } = montar(() => useCreatePursuit());
    const [suya, ajena] = [fichaKeys.estado("lic-1"), fichaKeys.estado("lic-2")];
    const abrir = lanzar(result.current, { licitacion_id: "lic-1" });

    expect(await invalidadasPor(client, [suya, ajena], abrir)).toEqual([suya]);
  });

  it("cambiar el estado actualiza el detalle, invalida lo que lo lee y cuenta como avance del pipeline", async () => {
    elegirOrganizacion(7);
    servir(() => ({ ...pursuit, status: "won", version: 2 }), [org(7)]);
    const client = crearQueryClientDePrueba();
    client.setQueryData(organizationKeys.all, [org(7)]);
    const { result } = montar(() => useUpdatePursuit(3), { client });
    // `usePursuit` lee el detalle con la organización en la clave.
    const detalle = [...pursuitKeys.detail("3"), 7];
    const afectadas = [
      detalle,
      [...pursuitKeys.list({}), 7],
      [...pursuitKeys.agenda, {}, 7],
      [...pursuitKeys.metrics, 7],
      pursuitKeys.cartera(7),
      // El Radar dice en qué fase va la oportunidad de cada fila.
      radarKeys.scoring,
    ];
    const ajenas = [[...pursuitKeys.detail("8"), 7], pursuitKeys.adjuntosPolitica, organizationKeys.all];
    const cambiar = lanzar(result.current, { status: "won" as const });

    expect(await invalidadasPor(client, [...afectadas, ...ajenas], cambiar)).toEqual(afectadas);
    expect(client.getQueryData(detalle)).toMatchObject({ version: 2 });
    expect(registrarEvento).toHaveBeenCalledWith("pursuit_estado_cambiado", { estado: "won" });
  });

  it("un PATCH que no toca el estado no cuenta como avance del pipeline ni relee el Radar", async () => {
    elegirOrganizacion(1);
    servir(() => ({ ...pursuit, offer_price_eur: 1000, version: 2 }), [org(1)]);

    const { client, result } = montar(() => useUpdatePursuit(1));
    const cambiar = lanzar(result.current, { offer_price_eur: 1000 });

    expect(await invalidadasPor(client, [radarKeys.scoring], cambiar)).toEqual([]);
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it("registrar solo el resultado relee el Radar: la API cierra la fase con él", async () => {
    elegirOrganizacion(1);
    servir(() => ({ ...pursuit, status: "won", outcome: "won", version: 2 }), [org(1)]);

    const { client, result } = montar(() => useUpdatePursuit(1));
    const cerrar = lanzar(result.current, { outcome: "won" as const });

    expect(await invalidadasPor(client, [radarKeys.scoring], cerrar)).toEqual([radarKeys.scoring]);
  });

  it("mover una tarjeta en el tablero también relee el Radar, aunque aplace el resto", async () => {
    elegirOrganizacion(1);
    servir(() => ({ ...pursuit, status: "qualifying", version: 2 }), [org(1)]);

    const { client, result } = montar(() => useMoverPursuit({}, { invalidar: false }));
    const mover = lanzar(result.current, { id: 1, status: "qualifying" as const });

    expect(await invalidadasPor(client, [radarKeys.scoring], mover)).toEqual([radarKeys.scoring]);
  });
});

describe("usePipelineAgenda", () => {
  it.each([
    ["sin organización ni filtros va sin query", [], { soloMios: false, tecnologia: null, ccaa: null }, ""],
    [
      "con todo traslada los cuatro filtros al backend",
      [org(1)],
      { soloMios: true, tecnologia: "SAP", ccaa: "MAD" },
      "?organization_id=1&solo_mios=true&tecnologia=SAP&ccaa=MAD",
    ],
  ])("%s", async (_caso, organizaciones, filtros, query) => {
    const fetchMock = servir(() => ({ items: [] }), organizaciones);

    const { result } = montar(() => usePipelineAgenda(filtros));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(pedidas(fetchMock, "/agenda")).toEqual([`GET /api/v1/pursuits/agenda${query}`]);
  });

  it("cambiar un filtro conserva la agenda anterior mientras llega la nueva", async () => {
    servir((url) => (url.includes("solo_mios=true") ? SIN_RESPUESTA : { items: [] }), [org(1)]);

    const { result, rerender } = montar(
      ({ soloMios }: { soloMios: boolean }) => usePipelineAgenda({ soloMios, tecnologia: null, ccaa: null }),
      { initialProps: { soloMios: false } },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const anterior = result.current.data;

    rerender({ soloMios: true });
    expect(result.current).toMatchObject({ isPending: false, isPlaceholderData: true });
    expect(result.current.data).toBe(anterior);
  });
});

describe("la organización activa en listados y escrituras", () => {
  it.each([
    ["el listado", () => usePursuits()],
    ["la agenda", () => usePipelineAgenda({ soloMios: false, tecnologia: null, ccaa: null })],
  ])("al cambiar de organización, %s no enseña los datos de la anterior", async (_caso, useConsulta) => {
    // Los de otro equipo no son «el dato de antes»: pintarlos bajo éste mentiría.
    elegirOrganizacion(2);
    const fetchMock = servir(
      (url) => (url.includes("organization_id=3") ? SIN_RESPUESTA : { items: [], total: 0 }),
      [org(2), org(3)],
    );
    const { result } = montar<{ data: unknown; isSuccess: boolean; isPending: boolean }, unknown>(useConsulta);
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    act(() => elegirOrganizacion(3));
    await waitFor(() => expect(pedidas(fetchMock, "organization_id=3")).toHaveLength(1));

    expect(result.current).toMatchObject({ data: undefined, isPending: true });
  });

  // Sin `organization_id` la API busca la oportunidad en la personal y responde
  // 404: desde un equipo no se podría guardar nada.
  it("guardar desde la ficha y mover en el tablero la mandan, y mover lleva la versión que se veía", async () => {
    elegirOrganizacion(2);
    const fetchMock = servir(() => pursuit, [org(2)]);
    const { result } = montar(() => ({ guardar: useUpdatePursuit(5), mover: useMoverPursuit() }));

    await act(() => result.current.guardar.mutateAsync({ status: "qualifying" }));
    await act(() => result.current.mover.mutateAsync({ id: 5, status: "qualifying", expected_version: 4 }));

    const ruta = "PATCH /api/v1/pursuits/5?organization_id=2";
    expect(pedidas(fetchMock, "PATCH")).toEqual([ruta, ruta]);
    // `expected_version` evita pisar el cambio que otra persona hizo mientras tanto.
    expect(cuerpos(fetchMock, "PATCH")).toEqual([
      { status: "qualifying" },
      { status: "qualifying", expected_version: 4 },
    ]);
  });
});

describe("usePursuit y la organización activa", () => {
  const EQUIPO = "GET /api/v1/pursuits/10?organization_id=21";
  const ORGANIZACIONES = [org(9, true), org(21)];
  /** Como el backend: sin organización responde por la personal, que no tiene este expediente. */
  const ficha = (url: string) =>
    url.includes("organization_id=") ? pursuit : respuesta(404, { detail: "Oportunidad no encontrada" });

  it("no pide la ficha hasta saber contra qué organización preguntar", async () => {
    const fetchMock = servir(ficha, ORGANIZACIONES);

    const { result } = montar(() => usePursuit("10"));
    // Por esto las pantallas miran `isPending` y no `isLoading`: con la consulta retenida `isLoading` es false.
    expect(result.current).toMatchObject({ isPending: true, isLoading: false });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(pedidas(fetchMock, "/pursuits/10")).toEqual([EQUIPO]);
  });

  it("con una organización por defecto ya confirmada no espera a /organizations", async () => {
    elegirOrganizacion(null, 21);
    const fetchMock = servir(ficha, SIN_RESPUESTA);

    const { result } = montar(() => usePursuit("10"));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(pedidas(fetchMock, "/pursuits/10")).toEqual([EQUIPO]);
  });

  it("si la adelantada ya no es la buena, la corrige en cuanto contesta /organizations", async () => {
    elegirOrganizacion(null, 40);
    const fetchMock = servir(ficha, ORGANIZACIONES);

    const { result } = montar(() => usePursuit("10"));
    await waitFor(() => expect(pedidas(fetchMock, "/pursuits/10")).toContain(EQUIPO));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(useOrganizationStore.getState().ultimaPorDefecto).toBe(21);
  });

  it("sin ninguna organización sí pregunta, y deja que el backend resuelva la personal", async () => {
    const fetchMock = servir(() => pursuit, []);

    const { result } = montar(() => usePursuit("10"));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(pedidas(fetchMock, "/pursuits/10")).toEqual(["GET /api/v1/pursuits/10"]);
  });
});

describe("useLicitacionesConPursuit", () => {
  const oportunidad = (licitacion_id: string) => ({ id: `op-${licitacion_id}`, licitacion_id });
  const PRIMERA = "GET /api/v1/pursuits?organization_id=7&limit=500&offset=0";

  it.each([
    [
      "junta todas las páginas, con el id de la oportunidad de cada expediente",
      { total: 3, paginas: { 0: ["A", "B"], 2: ["C"] } as Record<string, string[]> },
      ["A", "B", "C"],
      [PRIMERA, "GET /api/v1/pursuits?organization_id=7&limit=500&offset=2"],
    ],
    [
      "una página vacía corta aunque total diga más",
      { total: 10, paginas: { 0: ["A"] } as Record<string, string[]> },
      ["A"],
      [PRIMERA, "GET /api/v1/pursuits?organization_id=7&limit=500&offset=1"],
    ],
  ])("%s", async (_caso, { total, paginas }, ids, peticiones) => {
    elegirOrganizacion(7);
    const fetchMock = servir(
      (url) => ({ total, items: (paginas[url.split("offset=")[1]] ?? []).map(oportunidad) }),
      [org(7)],
    );

    const { result } = montar(() => useLicitacionesConPursuit());
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect([...(result.current.data ?? [])]).toEqual(ids.map((id) => [id, `op-${id}`]));
    expect(pedidas(fetchMock, "/pursuits")).toEqual(peticiones);
  });
});
