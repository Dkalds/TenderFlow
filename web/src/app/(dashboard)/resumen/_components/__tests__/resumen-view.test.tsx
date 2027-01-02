/**
 * La pantalla del Resumen con la API doblada: qué dice, qué se elige en el mapa y
 * a dónde manda. Dónde cae cada punto y qué frase toca lo prueban los tests de `_lib`.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { LiveRegion } from "@/components/live-region";
import { marcarDescartado } from "@/components/onboarding/descarte";
import { COSTA_ANCHA } from "@/generated/costa-curvas";
import type { PipelineAgendaItem } from "@/hooks/use-pursuits";
import type { LicitacionSummary, Schemas } from "@/lib/api-types";
import { useFilters } from "@/lib/filters";
import { conAmbito } from "@/test/con-ambito";
import { irA } from "@/test/navegacion-superficial";
import { apiDoble, servir } from "@/test/respuesta-api";
import { trazo } from "../../_lib/trazos";
import { ResumenView } from "../resumen-view";

const CIERRES = "GET /api/v1/analytics/calendario/vencimientos";
const AGENDA = "GET /api/v1/pursuits/agenda";
const RADAR = "GET /api/v1/analytics/scoring";
const METRICAS = "GET /api/v1/pursuits/metrics";
const LICITACIONES = "GET /api/v1/licitaciones/cursor";
const SEGUIDAS = "GET /api/v1/watchlist/items";

// jsdom no carga la hoja de estilos, y es la que dice qué fondo toca.
const fondo = document.createElement("style");
fondo.textContent = '[class*="costa/ancha"] { background-image: url("/costa/ancha.svg") }';
document.head.append(fondo);

/** Cierra algo hoy, 31 de diciembre, y el 8, el 12 y el 20 de enero. */
const cierres = (kpis: Partial<Schemas["VencimientosKpis"]> = {}): Schemas["VencimientosResult"] => ({
  desde: "2026-12-31",
  hasta: "2027-01-29",
  total: 40,
  // Dos sistemas dinámicos siguen vivos después, y uno más acaba antes.
  despues: 61,
  abiertas_despues: 63,
  dias: [
    { fecha: "2026-12-31", count: 4, importe: 0 },
    { fecha: "2027-01-08", count: 12, importe: 0 },
    { fecha: "2027-01-12", count: 9, importe: 0 },
    { fecha: "2027-01-20", count: 15, importe: 0 },
  ],
  dia_pico: { fecha: "2027-01-20", count: 15, importe: 0 },
  tramo_pico: { desde: "2027-01-08", hasta: "2027-01-12", count: 21 },
  kpis: {
    hoy: "2026-12-31",
    en_plazo: 180,
    abiertas: 183,
    vencen_hoy: 4,
    vencen_7d: 4,
    vencen_resto_mes: 4,
    ...kpis,
  },
});

const VIGO = {
  kind: "pursuit",
  licitacion_id: "EXP-1",
  pursuit_id: 7,
  titulo: "Soporte del padrón",
  organo: "Ayuntamiento de Vigo",
  due_date: "2026-12-31",
  due_hora: "14:00",
  decision: "go",
  status: "preparing",
  importe_publicado: 250_000,
} satisfies Partial<PipelineAgendaItem>;
const LEON = {
  kind: "pursuit",
  licitacion_id: "EXP-2",
  pursuit_id: 8,
  titulo: "Licencias ofimáticas",
  organo: "Universidad de León",
  due_date: "2027-01-08",
  decision: "pending",
  status: "qualifying",
  importe_publicado: 90_000,
} satisfies Partial<PipelineAgendaItem>;
const agenda = (...items: object[]) => ({
  items,
  kpis: {},
  contadores: { go_no_go: 2, accion_vencida: 0, plazo_semana: 3, plazo_semana_importe_eur: 0, sin_paso: 0 },
});

const recomendada = (id_externo: string, organo_contratacion: string, fecha_limite: string, score: number) =>
  ({
    id_externo,
    organo_contratacion,
    fecha_limite,
    score,
    titulo: "Nube híbrida",
    band: "Caliente",
  }) satisfies Schemas["ScoredOpportunity"];
const JAEN = recomendada("EXP-3", "Diputación de Jaén", "2027-01-20", 91.4);
const CANAL = recomendada("EXP-4", "Canal de Isabel II", "2027-01-12", 84);

/** Una cuenta en marcha, con algo que cierra hoy. */
const RESPUESTAS = (): Record<string, [number, unknown?]> => ({
  "GET /api/v1/organizations": [200, [{ id: 1, name: "Acme", role: "owner", is_personal: false }]],
  [CIERRES]: [200, cierres()],
  [AGENDA]: [200, agenda(VIGO, LEON)],
  [RADAR]: [200, { opportunities: [JAEN, CANAL], total_scored: 400 }],
  [METRICAS]: [
    200,
    {
      oportunidades_por_estado: [
        { estado: "preparing", n: 3 },
        { estado: "won", n: 5 },
      ],
      pipeline_value_eur: 1_200_000,
    },
  ],
  "GET /api/v1/analytics/resumen/novedades": [200, { count: 8, sample: [], desde: "2026-12-29T08:15:00+00:00" }],
  [LICITACIONES]: [200, { items: [] }],
});

/** La barra de ámbito vive en el marco, fuera de la pantalla. */
function BarraDeAmbito() {
  const { setCcaas } = useFilters();
  return ["Andalucía", "Galicia"].map((ccaa) => (
    <button key={ccaa} type="button" onClick={() => setCcaas([ccaa])}>
      Ver solo {ccaa}
    </button>
  ));
}

/** Con `tras`, la ruta `tarda` (la agenda) espera a esa promesa y lo demás llega antes. */
function montar(
  cambios: Record<string, [number, unknown?]> = {},
  ambito = "",
  tras?: Promise<void>,
  tarda = "/api/v1/pursuits/agenda",
) {
  irA(`/resumen${ambito}`);
  const api = apiDoble({ ...RESPUESTAS(), ...cambios });
  if (tras) {
    const { fetch } = globalThis;
    servir(async (url, _metodo, init) => {
      if (url.startsWith(tarda)) await tras;
      return fetch(url, init);
    });
  }
  render(
    <>
      <BarraDeAmbito />
      <ResumenView />
      <LiveRegion />
    </>,
    { wrapper: conAmbito(ambito, undefined, { hasMemory: true }) },
  );
  return api;
}

/** Por el final: jsdom pega el «Resumen.» que solo oye el lector de pantalla. */
const titular = (dice: string) => screen.findByRole("heading", { level: 1, name: (nombre) => nombre.endsWith(dice) });
const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const enlace = (name: string | RegExp) => screen.getByRole("link", { name });
const marca = (name: RegExp) => screen.findByRole("button", { name });
const ficha = () => within(screen.getByRole("region", { name: /elegid[ao]s?$/ }));
const tituloFicha = () => ficha().getByRole("heading").textContent;
const filtro = () => within(screen.getByRole("group", { name: "Qué se ve en la carta" }));
const anunciado = () => document.querySelector("[aria-live]")?.textContent;
const HOY = /^Hoy, 31 de diciembre$/;
const TRAMO = /^21 cierran/;

/** Como se pulsa de verdad: `fireEvent.click` no se lleva el foco. */
const pulsar = (elemento: HTMLElement) => {
  elemento.focus();
  fireEvent.click(elemento);
};
const focoEnLaPantalla = () => {
  expect(document.activeElement).not.toBe(document.body);
  expect(document.activeElement).toContainElement(screen.getByRole("heading", { level: 1 }));
};

beforeEach(() => {
  // Los primeros pasos tienen su propio test (`primeros-pasos.test.tsx`).
  marcarDescartado();
  // jsdom no mide: solo el dibujo tiene tamaño, y nada lo tapa.
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    return this.matches('[class*="costa/ancha"]') ? new DOMRect(0, 0, 1348, 640) : new DOMRect();
  });
});

describe("un día con un cierre tuyo", () => {
  it("el titular lo dice, el botón lleva a terminarlo y la ficha abre con él", async () => {
    montar();
    expect(await titular("Hoy cierran 4. Una es tuya.")).toBeInTheDocument();
    expect(screen.getByText("Presenta la oferta del Ayuntamiento de Vigo antes de las 14:00.")).toBeInTheDocument();
    expect(enlace("Terminar la oferta")).toHaveAttribute("href", "/oportunidades/7");

    expect(tituloFicha()).toBe("Soporte del padrón");
    expect(ficha().getByText("Cierra hoy a las 14:00")).toBeInTheDocument();
    expect(ficha().getByRole("link", { name: "Abrir en Oportunidades" })).toHaveAttribute("href", "/oportunidades/7");
  });

  it("elegir una marca, con el ratón o el teclado, cambia la ficha y lo anuncia", async () => {
    montar();
    const leon = await marca(/^Universidad de León\. Tuya\. Licencias ofimáticas, .*Cierra el 8 ene$/);
    expect(leon).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(leon);
    expect(leon).toHaveAttribute("aria-pressed", "true");
    expect(tituloFicha()).toBe("Licencias ofimáticas");
    expect(anunciado()).toBe("Universidad de León. Cierra el 8 ene");

    fireEvent.keyDown(await marca(/^91 Diputación de Jaén\. Para ti, Score 91\. Nube híbrida/), { key: "Enter" });
    expect(ficha().getByText("91 de 100, caliente")).toBeInTheDocument();
    expect(ficha().getByRole("link", { name: "Abrir en Radar" })).toHaveAttribute("href", "/radar?fila=EXP-3");
    expect(anunciado()).toBe("Diputación de Jaén. Cierra el 20 ene");
  });

  it.each([
    ["Intro", "Enter"],
    ["Espacio", " "],
  ])("con %s se eligen «Hoy» y las marcas, sin desplazar la página", async (_nombre, key) => {
    montar();
    // `false`: se evitó lo que la tecla hace de serie.
    expect(fireEvent.keyDown(await marca(HOY), { key })).toBe(false);
    expect(tituloFicha()).toBe("4 cierran");
    expect(fireEvent.keyDown(boton(/^Ayto\. de Vigo\. Tuya\./), { key })).toBe(false);
    expect(tituloFicha()).toBe("Soporte del padrón");
  });

  it("el filtro deja elegida la primera de su clase, y las demás dejan de poder pulsarse", async () => {
    montar();
    const vigo = await marca(/^Ayto\. de Vigo\. Tuya\./);
    const jaen = await marca(/^91 Diputación de Jaén\. Para ti/);
    const opciones = filtro();
    expect(opciones.getAllByRole("button").map((b) => b.textContent)).toEqual(["Todo", "Tuyas", "Para ti"]);

    fireEvent.click(opciones.getByRole("button", { name: "Para ti" }));
    expect(opciones.getByRole("button", { pressed: true })).toHaveTextContent("Para ti");
    expect(jaen).toHaveAttribute("aria-pressed", "true");
    expect(tituloFicha()).toBe("Nube híbrida");
    expect(vigo).toHaveAttribute("aria-disabled", "true");
    expect(vigo).toHaveAttribute("tabindex", "-1");
    fireEvent.click(vigo);
    fireEvent.keyDown(vigo, { key: "Enter" });
    expect(tituloFicha()).toBe("Nube híbrida");

    fireEvent.click(opciones.getByRole("button", { name: "Tuyas" }));
    expect(tituloFicha()).toBe("Soporte del padrón");
    expect(jaen).toHaveAttribute("aria-disabled", "true");

    // Todo devuelve las marcas y no toca lo elegido.
    fireEvent.click(opciones.getByRole("button", { name: "Todo" }));
    expect(tituloFicha()).toBe("Soporte del padrón");
    expect(jaen).not.toHaveAttribute("aria-disabled");
  });

  it("«Tuyas» respeta la que ya estaba elegida si es tuya, aunque no sea la primera", async () => {
    montar();
    fireEvent.click(await marca(/^Universidad de León\. Tuya\./));
    fireEvent.click(filtro().getByRole("button", { name: "Tuyas" }));
    expect(tituloFicha()).toBe("Licencias ofimáticas");
  });

  it("elegir un día con el filtro en «Para ti» vuelve a «Todo», y con él los días seguidos con más cierres", async () => {
    montar();
    await marca(TRAMO);
    fireEvent.click(filtro().getByRole("button", { name: "Para ti" }));
    expect(screen.queryByRole("button", { name: TRAMO })).toBeNull();

    fireEvent.click(boton(HOY));
    expect(filtro().getByRole("button", { name: "Todo" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(boton(TRAMO));
    expect(tituloFicha()).toBe("21 cierran");
    expect(filtro().getByRole("button", { name: "Todo" })).toHaveAttribute("aria-pressed", "true");
  });
});

it("las calientes que van sin nombre se eligen como las demás, y «Para ti» las deja encendidas", async () => {
  const sinSitio = ["Puerto de Gijón", "Aguas de Huelva"].map((organo, i) =>
    recomendada(`EXP-2${i}`, organo, "2027-01-15", 80 - i),
  );
  montar({ [RADAR]: [200, { opportunities: [JAEN, CANAL, ...sinSitio], total_scored: 400 }] });
  const huelva = await marca(/^Aguas de Huelva\. Para ti, Score 79\./);
  expect(huelva).toHaveTextContent("");

  fireEvent.click(boton("Para ti"));
  expect(huelva).not.toHaveAttribute("aria-disabled");
  fireEvent.click(huelva);
  expect(huelva).toHaveAttribute("aria-pressed", "true");
  expect(ficha().getByText("79 de 100, caliente")).toBeInTheDocument();
  expect(ficha().getByRole("link", { name: "Abrir en Radar" })).toHaveAttribute("href", "/radar?fila=EXP-21");
});

it("lo que ya sigues no se te recomienda, ni en el mapa ni en la puerta del Radar", async () => {
  montar({ [SEGUIDAS]: [200, { items: [{ id: 1, id_externo: "EXP-3" }] }] });
  expect(await marca(/^84 Canal de Isabel II\. Para ti/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Diputación de Jaén/ })).toBeNull();
  expect(enlace(/Radar$/)).toHaveAccessibleName(/^1\+ caliente por revisar/);
});

it("lo elegido sobrevive a un cambio de ámbito si sigue en él; si no, vuelve lo del titular", async () => {
  montar({ [RADAR]: [200, { opportunities: [{ ...JAEN, ccaa: "Andalucía" }, CANAL], total_scored: 400 }] });
  fireEvent.click(await marca(/^91 Diputación de Jaén/));

  fireEvent.click(boton("Ver solo Andalucía"));
  await waitFor(() => expect(screen.queryByRole("button", { name: /Canal de Isabel II/ })).toBeNull());
  expect(await marca(/^91 Diputación de Jaén/)).toHaveAttribute("aria-pressed", "true");
  expect(tituloFicha()).toBe("Nube híbrida");

  fireEvent.click(boton("Ver solo Galicia"));
  await waitFor(() => expect(tituloFicha()).toBe("Soporte del padrón"));
  expect(await marca(/^Ayto\. de Vigo/)).toHaveAttribute("aria-pressed", "true");
  expect(screen.queryByRole("button", { name: /Diputación de Jaén/ })).toBeNull();
});

it("si el ámbito se lleva lo elegido con «Para ti», el filtro vuelve a «Todo»: la ficha no enseña algo apagado", async () => {
  const radar = [
    { ...JAEN, ccaa: "Andalucía" },
    { ...CANAL, ccaa: "Galicia" },
  ];
  montar({ [RADAR]: [200, { opportunities: radar, total_scored: 400 }] });
  await marca(/^91 Diputación de Jaén/);
  fireEvent.click(boton("Para ti"));
  expect(boton("Para ti")).toHaveAttribute("aria-pressed", "true");

  fireEvent.click(boton("Ver solo Galicia"));
  await waitFor(() => expect(tituloFicha()).toBe("Soporte del padrón"));
  expect(boton("Todo")).toHaveAttribute("aria-pressed", "true");
  expect(await marca(/^Ayto\. de Vigo/)).not.toHaveAttribute("aria-disabled");
});

it("mientras llega el ámbito nuevo, lo del anterior se atenúa", async () => {
  montar();
  await marca(HOY);
  const pantalla = screen.getByRole("navigation", { name: "Sigue en" }).parentElement!;
  const ATENUADA = "[&>*]:opacity-60";
  expect(pantalla).not.toHaveClass(ATENUADA);

  fireEvent.click(boton("Ver solo Galicia"));
  expect(pantalla).toHaveAttribute("aria-busy", "true");
  expect(pantalla).toHaveClass(ATENUADA);
  await waitFor(() => expect(pantalla).toHaveAttribute("aria-busy", "false"));
  expect(pantalla).not.toHaveClass(ATENUADA);
});

describe("lo que dice el mapa", () => {
  const carta = () => screen.findByRole("group", { name: "Carta de cierres" });
  const el8 = (count: number) => ({ total: count, dias: [{ fecha: "2027-01-08", count, importe: 0 }] });

  it.each([
    ["una licitación mientras quepan", {}, "40 cierran", "una licitación"],
    ["varias cuando no caben", el8(900), "900 cierran", "hasta \\d+ licitaciones"],
  ])("cada punto es %s, en la leyenda y en su descripción", async (_caso, cambios, total, punto) => {
    montar({ [CIERRES]: [200, { ...cierres(), ...cambios }] });
    expect(await carta()).toHaveAccessibleDescription(
      new RegExp(`^${total} en los próximos 30 días\\. .* cada punto, ${punto}\\. `),
    );
    expect(screen.getByText(new RegExp(`^Cada punto, ${punto}$`))).toBeInTheDocument();
  });

  it("con un solo cierre todo va en singular", async () => {
    const tramo_pico = { desde: "2027-01-08", hasta: "2027-01-08", count: 1 };
    montar({ [CIERRES]: [200, { ...cierres(), ...el8(1), abiertas_despues: 1, tramo_pico }] });
    expect(await carta()).toHaveAccessibleDescription(/^1 cierra en los próximos 30 días\./);
    expect(boton("1 cierra del 8 de enero")).toBeInTheDocument();
    expect(enlace("1 cierra después del 29 de enero")).toBeInTheDocument();
  });

  it("cuenta los días que quedan hasta la del titular", async () => {
    montar({ [AGENDA]: [200, agenda(LEON)] });
    await titular("Hoy, nada tuyo. Quedan 8 días.");
    expect(within(await carta()).getByText("8 días")).toBeInTheDocument();
  });

  it("con acciones que vencen hoy el titular las dice y lleva a ellas", async () => {
    const conAccion = agenda(LEON);
    montar({ [AGENDA]: [200, { ...conAccion, contadores: { ...conAccion.contadores, accion_vencida: 3 } }] });
    await titular("Hay 3 acciones para hoy.");
    expect(enlace("Ver las acciones")).toHaveAttribute("href", "/mi-pipeline?filtro=accion_vencida");
  });

  it("marca el día elegido: hoy en su rótulo y otro en su curva", async () => {
    montar();
    const hoy = await marca(HOY);
    const { curvas, ancho, alto } = COSTA_ANCHA;
    const curvaDel8 = () => document.querySelector(`path[d="${trazo(curvas[8], 1348 / ancho, 640 / alto)}"]`);
    expect(hoy).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(hoy);
    expect(hoy).toHaveAttribute("aria-pressed", "true");
    expect(curvaDel8()).toBeNull();

    fireEvent.click(boton("Día siguiente con cierres"));
    expect(hoy).toHaveAttribute("aria-pressed", "false");
    expect(curvaDel8()).toHaveClass("stroke-foreground");
  });

  it("cuenta con todo lo que lo tapa, también con lo que aparece después", async () => {
    let mirados: Element[] = [];
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe = (elemento: Element) => mirados.push(elemento);
        disconnect = () => (mirados = []);
      },
    );
    const sinMirar = () => [...document.querySelectorAll("[data-ocupa]")].filter((el) => !mirados.includes(el));
    const { promise, resolve } = Promise.withResolvers<void>();
    const api = montar({ [CIERRES]: [200, { ...cierres(), abiertas_despues: 0 }] }, "", promise);
    // Los cierres ya están; el titular, su botón y la ficha esperan a la agenda.
    await screen.findByRole("link", { name: /de 183 en plazo/ });
    resolve();
    await carta();
    expect(sinMirar()).toEqual([]);

    api.respuestas[CIERRES] = [200, cierres()];
    fireEvent.click(boton("Ver solo Galicia"));
    await screen.findByRole("link", { name: /^63 cierran después/ });
    expect(sinMirar()).toEqual([]);
  });
});

describe("los días con cierres", () => {
  it("se recorren con las flechas de la ficha, que en el último ya no llevan a ninguno", async () => {
    const api = montar();
    fireEvent.click(await marca(HOY));
    expect(tituloFicha()).toBe("4 cierran");
    expect(ficha().getByText(/^Hoy, 1 es tuya/)).toBeInTheDocument();
    expect(anunciado()).toBe("4 cierran el jueves 31 de diciembre");
    const [anterior, siguiente] = [boton("Día anterior con cierres"), boton("Día siguiente con cierres")];
    expect(anterior).toHaveAttribute("aria-disabled", "true");

    fireEvent.click(siguiente);
    expect(tituloFicha()).toBe("12 cierran");
    expect(ficha().getByText("Viernes 8 de enero")).toBeInTheDocument();
    expect(ficha().getByRole("link", { name: "Ver las 12 en Licitaciones" })).toHaveAttribute(
      "href",
      "/detalle?solo_abiertas=true&cierre_desde=2027-01-08&cierre_hasta=2027-01-08",
    );
    await waitFor(() => expect(api.llamadas(LICITACIONES)).toHaveLength(2));
    expect(api.llamadas(LICITACIONES)[1].url).toMatch(/cierre_desde=2027-01-08&cierre_hasta=2027-01-08/);

    fireEvent.click(siguiente);
    fireEvent.click(siguiente);
    expect(tituloFicha()).toBe("15 cierran");
    expect(siguiente).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(siguiente);
    expect(tituloFicha()).toBe("15 cierran");
  });

  it("desde la ficha de una licitación también, y el foco se queda en la flecha", async () => {
    montar();
    await marca(/^Ayto\. de Vigo/);
    expect(tituloFicha()).toBe("Soporte del padrón");
    const siguiente = boton("Día siguiente con cierres");
    pulsar(siguiente);
    expect(tituloFicha()).toBe("12 cierran");
    expect(siguiente).toHaveFocus();
  });

  it("la que ya está presentada sigue contando como tuya en su día", async () => {
    const presentada = { ...VIGO, licitacion_id: "EXP-5", pursuit_id: 9, banda: "en_resolucion" };
    montar({ [AGENDA]: [200, agenda(VIGO, presentada)] });
    expect(await titular("Hoy cierran 4. Te queda una.")).toBeInTheDocument();
    fireEvent.click(await marca(HOY));
    expect(ficha().getByText(/^Hoy, 2 son tuyas/)).toBeInTheDocument();
  });

  it("tocar cerca de un punto elige su día, y en el mar no elige nada", async () => {
    montar();
    await marca(/^Ayto\. de Vigo/);
    const carta = screen.getByRole("group", { name: "Carta de cierres" });
    const puntos = [...carta.querySelectorAll("path")]
      .map((p) => p.getAttribute("d")!)
      .filter((d) => d.includes("h.01"));
    const [, x, y] = /^M([\d.]+) ([\d.]+)h/.exec(puntos.at(-1)!)!;

    fireEvent.pointerUp(carta, { pointerType: "touch", clientX: -500, clientY: -500 });
    expect(tituloFicha()).toBe("Soporte del padrón");
    fireEvent.pointerUp(carta, { pointerType: "touch", clientX: Number(x) + 3, clientY: Number(y) });
    expect(tituloFicha()).toBe("15 cierran");
  });

  it("los días seguidos con más cierres se abren a la vez y llevan a cada uno", async () => {
    montar();
    fireEvent.click(await marca(TRAMO));
    expect(ficha().getByText("Del 8 al 12 de enero")).toBeInTheDocument();
    expect(ficha().getByText("De las 183 en plazo, 1 es tuya")).toBeInTheDocument();
    const [anterior, siguiente] = [boton("Día anterior con cierres"), boton("Día siguiente con cierres")];

    fireEvent.click(ficha().getByRole("button", { name: /^Martes 12/ }));
    expect(tituloFicha()).toBe("9 cierran");
    // El día pulsado ya no está: el foco pasa al título, y las flechas son las mismas.
    expect(ficha().getByRole("heading")).toHaveFocus();
    expect(boton("Día anterior con cierres")).toBe(anterior);
    expect(boton("Día siguiente con cierres")).toBe(siguiente);
  });

  it("no cuentan como tuyas más de las que cierran con ese ámbito", async () => {
    const dias = [{ fecha: "2027-01-08", count: 12, importe: 0 }];
    montar({ [CIERRES]: [200, { ...cierres({ vencen_hoy: 0 }), dias }] }, "?q=nube");
    fireEvent.click(await marca(HOY));
    expect(tituloFicha()).toBe("Ninguna cierra");
    expect(ficha().getByText("Hoy")).toBeInTheDocument();
    expect(ficha().queryByText(/tuya/)).toBeNull();
  });

  it("las tuyas se cuentan todas, también las que no caben con nombre", async () => {
    const diez = Array.from({ length: 10 }, (_, i) => ({ ...LEON, licitacion_id: `EXP-1${i}` }));
    montar({ [AGENDA]: [200, agenda(...diez)] });
    fireEvent.click(await marca(TRAMO));
    expect(screen.getAllByRole("button", { name: /Tuya\./ }).length).toBeLessThan(10);
    expect(ficha().getByText("De las 183 en plazo, 10 son tuyas")).toBeInTheDocument();
    fireEvent.click(ficha().getByRole("button", { name: /^Viernes 8/ }));
    expect(ficha().getByText(/^En 8 días, 10 son tuyas/)).toBeInTheDocument();
  });

  it("lo que cierra más allá del mapa se cuenta y lleva a Licitaciones con esa fecha y tu ámbito", async () => {
    montar({}, "?tecnologia=SAP");
    await titular("Hoy cierran 4. Una es tuya.");
    expect(enlace("63 cierran después del 29 de enero")).toHaveAttribute(
      "href",
      "/detalle?tecnologia=SAP&solo_abiertas=true&cierre_desde=2027-01-30",
    );
  });
});

it("con pocas en plazo cada una lleva su nombre y su ficha lleva a Licitaciones", async () => {
  const items: LicitacionSummary[] = [
    {
      id_externo: "EXP/9",
      titulo: "Mantenimiento web",
      organo_contratacion: "Puerto de Gijón",
      fecha_limite: "2027-01-12",
    },
  ];
  montar({
    [CIERRES]: [200, { ...cierres({ abiertas: 1, vencen_hoy: 1 }), abiertas_despues: 0 }],
    [RADAR]: [200, { opportunities: [], total_scored: 0 }],
    [LICITACIONES]: [200, { items }],
  });
  fireEvent.click(await marca(/^Puerto de Gijón\. Mantenimiento web, sin importe\. Cierra el 12 ene$/));
  expect(ficha().getByText("Sin publicar")).toBeInTheDocument();
  expect(ficha().getByRole("link", { name: "Abrir en Licitaciones" })).toHaveAttribute("href", "/detalle?lic=EXP%2F9");
  expect(screen.queryByRole("link", { name: /después del/ })).toBeNull();
});

it("las cuatro puertas dicen su cifra y a dónde llevan", async () => {
  montar();
  const puertas = within(screen.getByRole("navigation", { name: "Sigue en" }));
  await puertas.findByText("nuevas desde el 30 de diciembre, de 183 en plazo");
  await puertas.findByText("calientes por revisar");
  await puertas.findByText(/^oportunidades, 1,2/);
  const leidas = puertas.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")]);
  expect(leidas).toEqual([
    [
      expect.stringMatching(/^2 decisiones Go\/No-Go y 3 ofertas por presentar en 7 días/),
      "/mi-pipeline?filtro=go_no_go",
    ],
    // Todas las que llegan son calientes y hay más puntuadas: puede haber más.
    [expect.stringMatching(/^2\+ calientes por revisar/), "/radar"],
    [expect.stringMatching(/^3 oportunidades, 1,2.*ponderados/), "/oportunidades"],
    [expect.stringMatching(/^8 nuevas desde el 30 de diciembre/), "/detalle?solo_abiertas=true&fecha_desde=2026-12-30"],
  ]);
  for (const destino of ["Agenda", "Radar", "Oportunidades", "Licitaciones"]) {
    expect(puertas.getByRole("link", { name: new RegExp(`${destino}$`) })).toBeInTheDocument();
  }
});

describe("cuando algo falla", () => {
  it("sin los cierres dice que no se pudo cargar, y «Reintentar» los vuelve a pedir", async () => {
    const api = montar({ [CIERRES]: [500, { detail: "boom" }] });
    expect(await titular("No se pudo cargar.")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Carta de cierres" })).toBeNull();
    // Lo demás sigue en su puerta.
    expect(await screen.findByText("calientes por revisar")).toBeInTheDocument();
    // Sin mapa no hay nada que filtrar.
    expect(screen.queryByRole("group", { name: "Qué se ve en la carta" })).toBeNull();

    api.respuestas[CIERRES] = [200, cierres()];
    pulsar(boton("Reintentar"));
    expect(anunciado()).toBe("Cargando de nuevo");
    expect(await titular("Hoy cierran 4. Una es tuya.")).toBeInTheDocument();
    focoEnLaPantalla();
    expect(api.llamadas(CIERRES)).toHaveLength(2);
    // Lo que no había fallado no se repite.
    expect(api.llamadas(AGENDA)).toHaveLength(1);
  });

  it("sin la agenda no afirma que no haya nada tuyo, y «Reintentar» la vuelve a pedir", async () => {
    const api = montar({ [AGENDA]: [500, { detail: "boom" }] });
    expect(await titular("Hoy cierran 4.")).toBeInTheDocument();
    expect(screen.getByText("No se pudo cargar tu agenda, así que aquí falta lo tuyo.")).toBeInTheDocument();
    expect(screen.queryByText(/nada tuyo|no es tuya/i)).toBeNull();

    api.respuestas[AGENDA] = [200, agenda(VIGO)];
    fireEvent.click(boton("Reintentar"));
    expect(await titular("Hoy cierran 4. Una es tuya.")).toBeInTheDocument();
    expect(api.llamadas(CIERRES)).toHaveLength(1);
  });

  it("la puerta que falla ofrece «Reintentar» y sigue llevando a su sitio, y las demás no se enteran", async () => {
    const api = montar({ [METRICAS]: [500, { detail: "boom" }] });
    const puertas = within(screen.getByRole("navigation", { name: "Sigue en" }));
    // Sin espacio: jsdom pega lo que solo oye el lector de pantalla.
    const reintentar = await puertas.findByRole("button", { name: /^Reintentar ?Oportunidades$/ });
    expect(puertas.getAllByText(/^No se pudo cargar/)).toHaveLength(1);
    expect(puertas.getByRole("link", { name: "Oportunidades" })).toHaveAttribute("href", "/oportunidades");
    expect(await puertas.findByRole("link", { name: /^2\+ calientes por revisar/ })).toBeInTheDocument();
    expect(await puertas.findByRole("link", { name: /de 183 en plazo/ })).toBeInTheDocument();

    api.respuestas[METRICAS] = RESPUESTAS()[METRICAS];
    pulsar(reintentar);
    expect(await puertas.findByRole("link", { name: /^3 oportunidades/ })).toBeInTheDocument();
    expect(anunciado()).toBe("Cargando de nuevo");
    focoEnLaPantalla();
    expect(api.llamadas(METRICAS)).toHaveLength(2);
    expect(api.llamadas(RADAR)).toHaveLength(1);
  });
});

it("con filtros y nada en plazo, «Quitar los filtros» los quita", async () => {
  const vacio = { ...cierres({ abiertas: 0, vencen_hoy: 0 }), total: 0, abiertas_despues: 0, dias: [] };
  const api = montar(
    {
      [CIERRES]: [200, { ...vacio, dia_pico: null, tramo_pico: null }],
      [AGENDA]: [200, agenda()],
      [RADAR]: [200, { opportunities: [], total_scored: 0 }],
    },
    "?ccaa=Ceuta",
  );
  expect(await titular("Nada en plazo. Filtra menos.")).toBeInTheDocument();
  expect(api.llamadas(CIERRES)[0].url).toContain("ccaa=Ceuta");

  api.respuestas[CIERRES] = [200, cierres()];
  api.respuestas[AGENDA] = [200, agenda(VIGO)];
  pulsar(boton("Quitar los filtros"));
  expect(anunciado()).toBe("Filtros quitados");
  expect(await titular("Hoy cierran 4. Una es tuya.")).toBeInTheDocument();
  expect(api.llamadas(CIERRES).at(-1)!.url).not.toContain("ccaa");
  focoEnLaPantalla();
});

/** Nada hecho todavía, y la banda de los primeros pasos sin ocultar. */
const CUENTA_NUEVA: Record<string, [number, unknown]> = {
  [AGENDA]: [200, agenda()],
  [METRICAS]: [200, { oportunidades_por_estado: [{ estado: "identified", n: 0 }], pipeline_value_eur: 0 }],
  "GET /api/v1/organizations/1/capabilities": [200, { organization_id: 1, campos_incompletos: ["facturacion"] }],
  "GET /api/v1/organizations/1/nifs": [200, { organization_id: 1, nifs: [] }],
  "GET /api/v1/watchlist/rules": [200, { items: [] }],
  "GET /api/v1/pursuits": [200, { items: [], total: 0 }],
};

describe("mientras la puntuación no sepa qué vende la empresa", () => {
  const AJUSTES = "/api/v1/organizations/1/settings";
  const puntuado = (afinidad_origen: string): [number, unknown] => [
    200,
    { opportunities: [JAEN, CANAL], total_scored: 400, signals: { afinidad_origen, perfil: "ok" } },
  ];
  const NOTA = /^No nos consta a qué se dedica tu empresa/;

  it("lo pregunta ahí mismo, y al guardarlo se va sin recargar y sin perder el foco", async () => {
    const api = montar({
      [RADAR]: puntuado("ninguno"),
      [`GET ${AJUSTES}`]: [200, { organization_id: 1, tecnologias_disponibles: ["ORACLE", "SAP"] }],
      [`PUT ${AJUSTES}`]: [200, { organization_id: 1 }],
    });
    fireEvent.click(await screen.findByRole("button", { name: "Elegir qué vendes" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: "SAP" }));
    api.respuestas[RADAR] = puntuado("organizacion");
    pulsar(boton("Guardar"));
    await waitFor(() => expect(screen.queryByText(NOTA)).not.toBeInTheDocument());
    focoEnLaPantalla();
    expect(api.llamadas(`PUT ${AJUSTES}`).map(({ cuerpo }) => cuerpo)).toEqual([{ tecnologias: ["SAP"] }]);
    expect(api.llamadas(RADAR)).toHaveLength(2);
  });

  it("no se suma a la pregunta por el NIF, que ya acaba en eso", async () => {
    window.localStorage.clear();
    const personal = { id: 1, name: "Noa Ruiz", role: "owner", is_personal: true };
    montar({ ...CUENTA_NUEVA, [RADAR]: puntuado("ninguno"), "GET /api/v1/organizations": [200, [personal]] });
    const ahoraNo = await screen.findByRole("button", { name: "Ahora no" });
    await marca(/^91 Diputación de Jaén/);
    expect(screen.queryByText(NOTA)).not.toBeInTheDocument();
    fireEvent.click(ahoraNo);
    expect(await screen.findByText(NOTA)).toBeInTheDocument();
  });

  it("espera a saber si toca preguntar antes el NIF: no sale para quitarse", async () => {
    window.localStorage.clear();
    const personal = { id: 1, name: "Noa Ruiz", role: "owner", is_personal: true };
    let llegan = () => {};
    const reglas = new Promise<void>((resuelve) => (llegan = resuelve));
    montar(
      { ...CUENTA_NUEVA, [RADAR]: puntuado("ninguno"), "GET /api/v1/organizations": [200, [personal]] },
      "",
      reglas,
      "/api/v1/watchlist/rules",
    );
    await marca(/^91 Diputación de Jaén/);
    expect(screen.queryByText(NOTA)).not.toBeInTheDocument();
    llegan();
    await screen.findByRole("button", { name: "Ahora no" });
    expect(screen.queryByText(NOTA)).not.toBeInTheDocument();
  });
});

it("en una cuenta nueva salen los primeros pasos en lugar de las puertas, y al ocultarlos vuelven", async () => {
  window.localStorage.clear();
  montar(CUENTA_NUEVA);
  expect(await titular("183 en plazo. Elige una.")).toBeInTheDocument();
  expect(enlace("Elegir en el Radar")).toHaveAttribute("href", "/radar");
  const pasos = await screen.findByRole("region", { name: "Primeros pasos" });
  expect(within(pasos).getAllByRole("link")).toHaveLength(3);
  expect(screen.queryByRole("navigation", { name: "Sigue en" })).toBeNull();

  fireEvent.click(boton("Ocultar los primeros pasos"));
  expect(screen.getByRole("navigation", { name: "Sigue en" })).toBeInTheDocument();
  // La banda se va con el foco dentro: lo recoge la pantalla.
  focoEnLaPantalla();
});
