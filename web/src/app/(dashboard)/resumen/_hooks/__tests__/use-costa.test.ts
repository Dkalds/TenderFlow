/**
 * Lo que el Resumen junta de sus consultas: qué se recomienda en cada ámbito, qué
 * espera a qué y que un fallo no se lleve a los demás. Las frases y las reglas de
 * cada pieza las prueban los tests de `_lib`; la pantalla, el de `resumen-view`.
 */
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { elegirOrganizacion, org, partida, pedidas, respuesta, servir, SIN_RESPUESTA } from "@/hooks/__tests__/entorno";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { LicitacionSummary, Schemas } from "@/lib/api-types";
import { conAmbito } from "@/test/con-ambito";
import { crearQueryClientDePrueba } from "@/test/query-client";
import type { Clase } from "../../_lib/cierres";
import { useCosta, type Costa } from "../use-costa";

const CIERRES = "/api/v1/analytics/calendario/vencimientos";
const AGENDA = "/api/v1/pursuits/agenda";
const RADAR = "/api/v1/analytics/scoring";
const METRICAS = "/api/v1/pursuits/metrics";
const SEGUIDAS = "/api/v1/watchlist/items";
const NOVEDADES = "/api/v1/analytics/resumen/novedades";
const LICITACIONES = "/api/v1/licitaciones/cursor";

const FALLO = respuesta(500, { detail: "boom" });

const cierres = (abiertas = 183): Schemas["VencimientosResult"] => ({
  desde: "2026-12-31",
  hasta: "2027-01-29",
  total: 40,
  despues: 61,
  abiertas_despues: 63,
  dias: [
    { fecha: "2026-12-31", count: 4, importe: 0 },
    { fecha: "2027-01-08", count: 12, importe: 0 },
  ],
  dia_pico: { fecha: "2027-01-08", count: 12, importe: 0 },
  tramo_pico: { desde: "2027-01-08", hasta: "2027-01-12", count: 21 },
  // Las tres distintas: el titular solo habla de las de hoy.
  kpis: { hoy: "2026-12-31", en_plazo: 180, abiertas, vencen_hoy: 4, vencen_7d: 9, vencen_resto_mes: 6 },
});

const agenda = (...items: Partial<PipelineAgendaItem>[]) => ({
  items,
  kpis: {},
  contadores: { go_no_go: 2, accion_vencida: 0, plazo_semana: 0, plazo_semana_importe_eur: 0, sin_paso: 0 },
});
const TUYA = {
  kind: "pursuit",
  licitacion_id: "EXP-1",
  pursuit_id: 7,
  titulo: "Soporte del padrón",
  organo: "Ayuntamiento de Vigo",
  due_date: "2027-01-08",
  decision: "go",
  status: "preparing",
} satisfies Partial<PipelineAgendaItem>;

const recomendada = (id_externo: string, ccaa: string, importe: number): Schemas["ScoredOpportunity"] => ({
  id_externo,
  ccaa,
  importe,
  titulo: "Nube híbrida",
  fecha_limite: "2027-01-08",
  score: 91,
  band: "Caliente",
});
const radar = (...opportunities: Schemas["ScoredOpportunity"][]) => ({
  opportunities,
  total_scored: opportunities.length,
});
const JAEN = { ...recomendada("JAEN", "Andalucía", 250_000), fecha_publicacion: "2026-12-20" };
const CANAL = { ...recomendada("CANAL", "Madrid", 90_000), fecha_publicacion: "2026-12-10" };

/** Con `won` a cero la organización no ha abierto nunca una oportunidad. */
const metricas = (won: number) => ({
  pipeline_value_eur: 0,
  oportunidades_por_estado: [
    { estado: "identified", n: 0 },
    { estado: "won", n: won },
  ],
});

const OTRA: LicitacionSummary = { id_externo: "OTRA", titulo: "Mantenimiento web", fecha_limite: "2027-01-12" };

const API = (): Record<string, unknown> => ({
  [CIERRES]: cierres(),
  [AGENDA]: agenda(),
  [RADAR]: radar(JAEN, CANAL),
  [METRICAS]: metricas(5),
  [SEGUIDAS]: { items: [] },
  [NOVEDADES]: { count: 8, sample: [], desde: "2026-12-29T08:15:00+00:00" },
  [LICITACIONES]: { items: [OTRA] },
});

/** El hook con la API doblada: `api` se puede cambiar después de montar. */
function montar(cambios: Record<string, unknown> = {}, ambito = "") {
  const api = { ...API(), ...cambios };
  const fetchMock = servir((url) => api[url.split("?")[0]] ?? respuesta(404, {}), [org(7)]);
  const client = crearQueryClientDePrueba();
  const vista = renderHook(useCosta, { wrapper: conAmbito(ambito, client, { hasMemory: true }) });
  return { ...vista, api, client, peticiones: (ruta = "") => pedidas(fetchMock, ruta) };
}

const listo = (result: { current: Costa }) => waitFor(() => expect(result.current.mapaListo).toBe(true));
const marcas = ({ marcas }: Costa, clase: Clase) => marcas.filter((m) => m.clase === clase).map(({ id }) => id);
const comoVan = ({ puertas }: Costa) =>
  Object.fromEntries(
    puertas.map(({ destino, puerta, falla }) => [destino, falla ? "falla" : puerta ? "abierta" : "pendiente"]),
  );
const ABIERTAS = { Agenda: "abierta", Radar: "abierta", Oportunidades: "abierta", Licitaciones: "abierta" };

/** Una respuesta que llega cuando el test lo dice. */
function retenida(cuerpo: unknown) {
  let soltar = () => {};
  const promesa = new Promise((resolver) => {
    soltar = () => resolver(cuerpo);
  });
  return { promesa, soltar: () => act(async () => soltar()) };
}

beforeEach(() => elegirOrganizacion(7));

describe("«Para ti» no sale del ámbito", () => {
  it.each([
    "q=erp",
    "provincia=Jaén",
    "procedimiento=1",
    "estado=PUB",
    // Se pide solo con la primera.
    "tecnologia=SAP,Oracle",
  ])("con ?%s no recomienda nada: el Radar no filtra por eso", async (filtro) => {
    const { result } = montar({}, `?${filtro}`);
    await listo(result);
    expect(marcas(result.current, "parati")).toEqual([]);
    // El Radar sí contestó, y su puerta cuenta lo suyo.
    expect(result.current.puertas.find(({ destino }) => destino === "Radar")?.puerta?.numero).toBe("2");
  });

  it.each([
    ["", ["JAEN", "CANAL"]],
    ["?solo_abiertas=true", ["JAEN", "CANAL"]],
    ["?tecnologia=SAP", ["JAEN", "CANAL"]],
    ["?ccaa=Galicia,Madrid", ["CANAL"]],
    ["?importe_min=100000", ["JAEN"]],
    ["?importe_max=100000", ["CANAL"]],
    ["?ccaa=Andalucía&importe_max=100000", []],
    ["?fecha_desde=2026-12-20", ["JAEN"]],
    ["?fecha_hasta=2026-12-19", ["CANAL"]],
  ])("con «%s» recomienda las que cumplen: %j", async (ambito, esperadas) => {
    const { result } = montar({}, ambito);
    await listo(result);
    expect(marcas(result.current, "parati")).toEqual(esperadas);
  });

  it("la agenda se pide con la tecnología y la comunidad, y el Radar con la tecnología", async () => {
    const { result, peticiones } = montar({}, "?tecnologia=SAP&ccaa=Galicia,Madrid&importe_min=5000");
    await listo(result);
    const [[, deAgenda]] = peticiones(AGENDA).map(partida);
    expect(deAgenda).toEqual({ organization_id: "7", tecnologia: "SAP", ccaa: "Galicia,Madrid" });
    const [[, deRadar]] = peticiones(RADAR).map(partida);
    expect(deRadar).toMatchObject({ organization_id: "7", tecnologia: "SAP" });
  });

  it("lo que ya sigues no se recomienda ni lo cuenta la puerta del Radar", async () => {
    const { result } = montar({ [SEGUIDAS]: { items: [{ id_externo: "JAEN" }] } });
    await listo(result);
    expect(marcas(result.current, "parati")).toEqual(["CANAL"]);
    expect(result.current.puertas[1].puerta?.numero).toBe("1");
  });

  it("hasta saber qué sigues no se pinta el mapa ni la cifra del Radar", async () => {
    const seguidas = retenida({ items: [{ id_externo: "JAEN" }] });
    const { result } = montar({ [AGENDA]: agenda(TUYA), [SEGUIDAS]: seguidas.promesa });
    await waitFor(() => expect(comoVan(result.current)).toEqual({ ...ABIERTAS, Radar: "pendiente" }));
    // El titular es de lo tuyo y no tiene por qué esperar.
    expect(result.current.titular).not.toBeNull();
    expect(result.current.mapaListo).toBe(false);

    await seguidas.soltar();
    await listo(result);
    expect(marcas(result.current, "parati")).toEqual(["CANAL"]);
  });
});

describe("con pocas en plazo cada una lleva su nombre", () => {
  it.each([1, 12])("con %i se piden todas y no se marca el tramo con más cierres", async (enPlazo) => {
    const items = Array.from({ length: enPlazo }, (_, i) => ({ ...OTRA, id_externo: `OTRA-${i}` }));
    const { result, peticiones } = montar({ [CIERRES]: cierres(enPlazo), [LICITACIONES]: { items } });
    await listo(result);
    expect(result.current.sonPocas).toBe(true);
    expect(marcas(result.current, "otra")).toEqual(items.map(({ id_externo }) => id_externo));
    expect(result.current.tramo).toBeNull();
    const [[, query]] = peticiones(LICITACIONES).map(partida);
    expect(query).toMatchObject({ cierre_desde: "2026-12-31", limit: "12" });
  });

  it.each([0, 13])("con %i no se piden, y el tramo va en días desde hoy", async (enPlazo) => {
    const { result, peticiones } = montar({ [CIERRES]: cierres(enPlazo) });
    await listo(result);
    expect(result.current.sonPocas).toBe(false);
    expect(marcas(result.current, "otra")).toEqual([]);
    expect(result.current.tramo).toEqual({ desde: "2027-01-08", hasta: "2027-01-12", count: 21, de: 8, a: 12 });
    expect(peticiones(LICITACIONES)).toEqual([]);
  });

  it("si falta alguna no cree que estén todas: un sistema dinámico en plazo no es un cierre", async () => {
    const { result } = montar({ [CIERRES]: cierres(2), [LICITACIONES]: { items: [OTRA] } });
    await listo(result);
    expect(result.current.sonPocas).toBe(false);
    expect(marcas(result.current, "otra")).toEqual([]);
    expect(result.current.tramo).toMatchObject({ de: 8, a: 12 });
  });

  it("el mapa las espera: al llegar después, sus nombres moverían los demás", async () => {
    const lista = retenida({ items: [OTRA] });
    const { result } = montar({ [CIERRES]: cierres(1), [AGENDA]: agenda(TUYA), [LICITACIONES]: lista.promesa });
    await waitFor(() => expect(comoVan(result.current)).toEqual(ABIERTAS));
    expect(result.current.titular).not.toBeNull();
    expect(result.current.mapaListo).toBe(false);

    await lista.soltar();
    await listo(result);
    expect(result.current.marcas.map(({ id }) => id)).toEqual(["EXP-1", "JAEN", "CANAL", "OTRA"]);
  });

  it("si fallan sus nombres se queda en puntos, con el tramo por elegir, y reintentar los trae", async () => {
    const { result, api } = montar({ [CIERRES]: cierres(1), [LICITACIONES]: FALLO });
    await listo(result);
    expect(result.current.sonPocas).toBe(false);
    expect(result.current.tramo).toMatchObject({ de: 8, a: 12 });

    api[LICITACIONES] = { items: [OTRA] };
    act(() => result.current.reintentar());
    await waitFor(() => expect(marcas(result.current, "otra")).toEqual(["OTRA"]));
    expect(result.current.tramo).toBeNull();
  });
});

describe("el titular sale de los días del calendario", () => {
  it("con cierres hoy cuenta los de hoy, no los de la semana", async () => {
    const { result } = montar();
    await listo(result);
    expect(result.current.titular?.lineas[0]).toBe("Hoy cierran 4.");
  });

  it.each([
    ["con perfil, dice cuál encaja", "organizacion", /^La que más encaja contigo es la/],
    ["sin perfil, solo cuál puntúa más", "ninguno", /^La de más puntuación en el Radar es la/],
  ])("%s", async (_caso, afinidad_origen, dice) => {
    const { result } = montar({ [RADAR]: { ...radar(JAEN), signals: { afinidad_origen, perfil: "ok" } } });
    await listo(result);
    expect(result.current.titular?.texto).toMatch(dice);
  });

  it("sin cierres hoy apunta al primer día que los tiene, y no al que más", async () => {
    const calendario = cierres();
    const { result } = montar({
      [RADAR]: radar(),
      [CIERRES]: {
        ...calendario,
        dias: [
          { fecha: "2027-01-04", count: 2, importe: 0 },
          { fecha: "2027-01-08", count: 12, importe: 0 },
        ],
        kpis: { ...calendario.kpis, vencen_hoy: 0 },
      },
    });
    await listo(result);
    expect(result.current.titular?.seleccion).toEqual({ tipo: "dia", dia: 4 });
  });

  it("a quien empieza le abre el día con más cierres", async () => {
    const { result } = montar({ [METRICAS]: metricas(0) });
    await listo(result);
    expect(result.current.titular?.seleccion).toEqual({ tipo: "dia", dia: 8 });
  });
});

describe("lo tuyo, con un filtro que la agenda no aplica", () => {
  const FUERA = { ...TUYA, licitacion_id: "FUERA", pursuit_id: 8, due_date: "2026-12-31" };
  const DESPACHADA = { ...TUYA, licitacion_id: "PRESENTADA", pursuit_id: 9, due_date: "2026-12-31" };
  const presentada = { ...DESPACHADA, banda: "en_resolucion" } satisfies Partial<PipelineAgendaItem>;

  it("solo es tuyo lo que cae en él, y se pregunta con el ámbito entero", async () => {
    const { result, peticiones } = montar(
      { [AGENDA]: agenda(TUYA, FUERA), [LICITACIONES]: { items: [{ id_externo: "EXP-1" }] } },
      "?provincia=Jaén&tecnologia=SAP",
    );
    await listo(result);
    expect(marcas(result.current, "tuya")).toEqual(["EXP-1"]);
    // Hay otra que cierra hoy: lo que no se ve es por los filtros, y la frase lo dice.
    expect(result.current.titular?.lineas).toEqual(["Hoy, nada tuyo.", "Quedan 8 días."]);
    expect(result.current.titular?.texto).toMatch(/^Con estos filtros, /);
    const [pedida] = peticiones(LICITACIONES);
    const { searchParams } = new URL(pedida.split(" ")[1], "http://api");
    expect(searchParams.getAll("ids")).toEqual(["FUERA", "EXP-1"]);
    expect(searchParams.get("provincia")).toBe("Jaén");
    expect(searchParams.get("tecnologia")).toBe("SAP");
  });

  it.each(["", "?tecnologia=SAP&ccaa=Galicia&solo_abiertas=true"])(
    "con «%s» no se pregunta: la agenda ya viene filtrada",
    async (ambito) => {
      const { result, peticiones } = montar({ [AGENDA]: agenda(TUYA) }, ambito);
      await listo(result);
      expect(marcas(result.current, "tuya")).toHaveLength(1);
      expect(peticiones(LICITACIONES)).toEqual([]);
    },
  );

  it("sin nada tuyo tampoco se pregunta", async () => {
    const { result, peticiones } = montar({}, "?provincia=Jaén");
    await listo(result);
    expect(peticiones(LICITACIONES)).toEqual([]);
  });

  it("hasta saberlo no hay titular, y si falla dice que falta lo tuyo; reintentar lo trae", async () => {
    const respuestaDelAmbito = retenida(FALLO);
    const { result, api } = montar(
      { [AGENDA]: agenda(TUYA), [LICITACIONES]: respuestaDelAmbito.promesa },
      "?provincia=Jaén",
    );
    await waitFor(() => expect(comoVan(result.current)).toEqual(ABIERTAS));
    expect(result.current.titular).toBeNull();

    await respuestaDelAmbito.soltar();
    await waitFor(() => expect(result.current.titular?.texto).toMatch(/^No se pudo cargar tu agenda/));

    api[LICITACIONES] = { items: [{ id_externo: "EXP-1" }] };
    act(() => result.current.reintentar());
    await waitFor(() => expect(result.current.titular?.lineas[1]).toBe("Quedan 8 días."));
  });

  it("lo ya presentado que cerraba hoy cuenta como tuyo si cae en el ámbito", async () => {
    const { result } = montar({ [AGENDA]: agenda(presentada) });
    await listo(result);
    expect(marcas(result.current, "tuya")).toEqual([]);
    expect([...result.current.delEquipo]).toEqual([["PRESENTADA", 0]]);
    expect(result.current.titular?.lineas).toEqual(["Hoy cierran 4.", "Nada más tuyo."]);

    const fuera = montar({ [AGENDA]: agenda(presentada), [LICITACIONES]: { items: [] } }, "?provincia=Jaén");
    await listo(fuera.result);
    expect(fuera.result.current.titular?.lineas).toEqual(["Hoy cierran 4.", "Nada tuyo."]);
  });

  it.each<[string, Partial<PipelineAgendaItem>]>([
    ["descartada con un No-Go", { decision: "no_go" }],
    ["de un expediente ya cerrado", { banda: "plazo_pasado", expediente_cerrado: true }],
  ])("la ficha de su día no llama tuya a una %s, y el mapa tampoco la recomienda", async (_caso, cambios) => {
    const { result } = montar({
      [CIERRES]: cierres(1),
      [AGENDA]: agenda({ ...TUYA, ...cambios }),
      [LICITACIONES]: { items: [{ id_externo: TUYA.licitacion_id, titulo: "ERP", fecha_limite: TUYA.due_date }] },
    });
    await listo(result);
    expect(result.current.delEquipo.size).toBe(0);
    expect(result.current.marcas.map(({ id }) => id)).toEqual(["JAEN", "CANAL"]);
  });
});

const FUENTES = [
  ["Agenda", AGENDA],
  ["Radar", RADAR],
  ["Oportunidades", METRICAS],
  ["Licitaciones", CIERRES],
] as const;

describe("cada puerta va por su cuenta", () => {
  it.each(FUENTES)("%s pendiente no retiene a las demás", async (destino, ruta) => {
    const { result } = montar({ [ruta]: SIN_RESPUESTA });
    await waitFor(() => expect(comoVan(result.current)).toEqual({ ...ABIERTAS, [destino]: "pendiente" }));
  });

  it.each(FUENTES)("%s con error no tumba a las demás", async (destino, ruta) => {
    const { result } = montar({ [ruta]: FALLO });
    await waitFor(() => expect(comoVan(result.current)).toEqual({ ...ABIERTAS, [destino]: "falla" }));
    // Solo sin los cierres no hay mapa que enseñar.
    expect(result.current.error != null).toBe(destino === "Licitaciones");
    expect(result.current.mapaListo).toBe(destino !== "Licitaciones");
  });

  it("las nuevas de Licitaciones empiezan en la fecha del ámbito si es posterior a tu última visita", async () => {
    const { result, client } = montar({}, "?fecha_desde=2026-12-31");
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(result.current.puertas[3].puerta).toMatchObject({
      numero: "8",
      texto: "nuevas hoy, de 183 en plazo",
      href: expect.stringMatching(/&fecha_desde=2026-12-31$/),
    });
  });

  it("Licitaciones espera a saber cuántas son nuevas: su cifra no cambia ya pintada", async () => {
    const { result } = montar({ [NOVEDADES]: SIN_RESPUESTA });
    await waitFor(() => expect(comoVan(result.current)).toEqual({ ...ABIERTAS, Licitaciones: "pendiente" }));
  });

  it("sin las novedades, Licitaciones dice su cifra sin las nuevas", async () => {
    const { result, client, peticiones } = montar({ [NOVEDADES]: FALLO });
    await listo(result);
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(peticiones(NOVEDADES)).toHaveLength(1);
    expect(result.current.puertas[3]).toMatchObject({
      falla: false,
      puerta: { numero: "183", texto: "licitaciones en plazo" },
    });
  });

  it.each(FUENTES)("reintentar con %s caída solo la repite a ella", async (destino, ruta) => {
    const { result, api, peticiones } = montar({ [ruta]: FALLO });
    await waitFor(() => expect(comoVan(result.current)).toEqual({ ...ABIERTAS, [destino]: "falla" }));
    const antes = peticiones().length;

    api[ruta] = API()[ruta];
    act(() => result.current.reintentar());
    await waitFor(() => expect(comoVan(result.current)).toEqual(ABIERTAS));
    expect(
      peticiones()
        .slice(antes)
        .map((p) => partida(p)[0]),
    ).toEqual([`GET ${ruta}`]);
  });

  it("reintentar con varias caídas las repite todas a la vez", async () => {
    const { result, peticiones } = montar({ [AGENDA]: FALLO, [METRICAS]: FALLO });
    await waitFor(() =>
      expect(comoVan(result.current)).toEqual({ ...ABIERTAS, Agenda: "falla", Oportunidades: "falla" }),
    );
    act(() => result.current.reintentar());
    await waitFor(() => expect(peticiones(METRICAS)).toHaveLength(2));
    expect(peticiones(AGENDA)).toHaveLength(2);
    expect(peticiones(RADAR)).toHaveLength(1);
  });
});

describe("una cuenta nueva", () => {
  const invitaAElegir = ({ titular }: Costa) => titular?.lineas[1] === "Elige una.";

  it("lo es si las métricas dicen que nunca tuvo una oportunidad", async () => {
    const { result } = montar({ [METRICAS]: metricas(0) });
    await listo(result);
    expect(invitaAElegir(result.current)).toBe(true);
  });

  it.each([
    ["tuvo alguna, aunque ya no quede ninguna abierta", metricas(1)],
    ["las métricas llegan sin el reparto por estado", { pipeline_value_eur: 0 }],
    ["las métricas fallan", FALLO],
  ])("no lo es si %s", async (_caso, cuerpo) => {
    const { result } = montar({ [METRICAS]: cuerpo });
    await listo(result);
    expect(invitaAElegir(result.current)).toBe(false);
  });

  it("mientras las métricas no llegan no hay titular, salvo que haya algo tuyo", async () => {
    const { result } = montar({ [METRICAS]: SIN_RESPUESTA });
    await waitFor(() => expect(comoVan(result.current)).toEqual({ ...ABIERTAS, Oportunidades: "pendiente" }));
    expect(result.current.titular).toBeNull();

    const conAlgo = montar({ [METRICAS]: SIN_RESPUESTA, [AGENDA]: agenda(TUYA) });
    await listo(conAlgo.result);
    expect(conAlgo.result.current.titular?.lineas).toEqual(["Hoy, nada tuyo.", "Quedan 8 días."]);
  });
});

describe("al cambiar de ámbito", () => {
  it.each([
    ["los cierres", CIERRES],
    ["la agenda", AGENDA],
    ["el Radar", RADAR],
  ])("lo de antes sigue a la vista, y se avisa, hasta que llegan %s", async (_quien, ruta) => {
    const { result, api, client } = montar({}, "?tecnologia=SAP");
    await listo(result);
    expect(result.current.anterior).toBe(false);

    const nueva = retenida(API()[ruta]);
    api[ruta] = nueva.promesa;
    await act(async () => result.current.quitarFiltros());
    // Las demás ya han llegado: el aviso es de la que falta.
    await waitFor(() => expect(client.isFetching()).toBe(1));
    expect(result.current.anterior).toBe(true);
    expect(result.current.titular).not.toBeNull();

    await nueva.soltar();
    await waitFor(() => expect(result.current.anterior).toBe(false));
  });

  it("Licitaciones no junta las nuevas del ámbito de ahora con el total del de antes", async () => {
    const { result, api, client } = montar({}, "?tecnologia=SAP");
    await listo(result);

    const nueva = retenida(cierres(400));
    api[CIERRES] = nueva.promesa;
    await act(async () => result.current.quitarFiltros());
    await waitFor(() => expect(client.isFetching()).toBe(1));
    expect(comoVan(result.current).Licitaciones).toBe("pendiente");

    await nueva.soltar();
    await waitFor(() => expect(result.current.puertas[3].puerta?.texto).toContain("de 400 en plazo"));
  });
});
