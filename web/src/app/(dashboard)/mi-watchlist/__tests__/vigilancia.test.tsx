/**
 * La pestaña «Vigilancia» con la página entera y la API doblada: qué toca hacer el
 * primer día, qué espera por ti y qué pasa al resolverlo.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import MiWatchlistPage from "@/app/(dashboard)/mi-watchlist/page";
// La página los carga aparte: aquí ya están, para que el primer test no espere a compilarlos.
import "@/app/(dashboard)/mi-watchlist/_components/vigilancia";
import "@/app/(dashboard)/mi-watchlist/_components/nueva-por-frase";
import "@/app/(dashboard)/mi-watchlist/_components/horizonte";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";
import type { ApiRule, MatchItem } from "../_hooks/watchlist-rule-types";
import { reglaSoloPalabra } from "./regla";

const dentroDe = (dias: number) => new Date(Date.now() + dias * 86_400_000).toISOString();

const licitacion = (id_externo: string, over: Partial<MatchItem> = {}) =>
  ({
    id_externo,
    titulo: `Expediente ${id_externo}`,
    organo_contratacion: `Órgano ${id_externo}`,
    estado: "PUB",
    fecha_publicacion: dentroDe(-1),
    fecha_limite: dentroDe(10),
    importe: 1000,
    ...over,
  }) as MatchItem;

const SAP = reglaSoloPalabra({ id: 1, nombre: "SAP", match_count: 2 });
const NUBE = reglaSoloPalabra({ id: 2, nombre: "Nube", keyword: "nube", match_count: 1 });
const ADJUDICADA = { subtipo: "adjudicado", titulo: "Adjudicado a Indra", cuando: "2026-12-30" };

interface Mundo {
  reglas?: ApiRule[];
  sugeridas?: ApiRule[];
  /** Lo que trae cada regla, por su id. */
  traen?: Record<number, MatchItem[]>;
  enJuego?: { id: string; licitacion_id: string }[];
  vencen?: unknown;
  /** La regla que no responde, por su id. */
  caida?: number;
  /** Lo que ha cambiado en lo que se sigue. */
  cambios?: unknown[];
  organizaciones?: unknown[];
  pospuestas?: ReturnType<typeof pospuesta>[];
}

const pospuesta = (id_externo: string, hasta: string, over = {}) => ({
  id_externo,
  accion: "posponer",
  hasta,
  creado: dentroDe(-8),
  vigente: new Date(hasta) > new Date(),
  restaurado_at: null as string | null,
  ...over,
});

function montar({
  reglas = [],
  sugeridas = [],
  traen = {},
  enJuego = [],
  vencen,
  caida,
  cambios = [],
  organizaciones = [],
  pospuestas = [],
}: Mundo = {}) {
  const descartes: string[] = pospuestas.filter((d) => d.vigente).map((d) => d.id_externo);
  /** Como la API: lo escrito en las reglas sale en la lista siguiente. */
  const escribir = (metodo: string, ruta: string, cuerpo: Partial<ApiRule>) => {
    const id = Number(/rules\/(\d+)$/.exec(ruta)?.[1]);
    if (metodo === "POST") reglas = [...reglas, reglaSoloPalabra({ ...cuerpo, id: 100 + reglas.length })];
    if (metodo === "PUT") reglas = reglas.map((regla) => (regla.id === id ? { ...regla, ...cuerpo } : regla));
    if (metodo === "DELETE") reglas = reglas.filter((regla) => regla.id !== id);
  };
  const api = servir((url, metodo, init) => {
    const ruta = url.split("?")[0];
    if (ruta === "/api/v1/radar/dismissals") {
      if (metodo === "POST") descartes.push(JSON.parse(String(init?.body)).id_externo);
      return { ids: descartes, historial: pospuestas };
    }
    if (ruta.endsWith("/desde-mi-ultima-visita/visto")) cambios = [];
    if (metodo !== "GET") {
      if (ruta.startsWith("/api/v1/watchlist/rules")) escribir(metodo, ruta, JSON.parse(String(init?.body ?? "{}")));
      return { id: 99 };
    }
    if (ruta === "/api/v1/watchlist/rules") return { items: reglas, sugeridas };
    if (ruta === "/api/v1/watchlist/rules/vencimientos") return vencen ?? { items: [], total: 0 };
    if (ruta === "/api/v1/pursuits") return { items: enJuego, total: enJuego.length };
    if (ruta.endsWith("/desde-mi-ultima-visita")) return { desde: "2026-12-28T09:00:00Z", items: cambios };
    const [, id] = /rules\/(\d+)\/matches$/.exec(ruta) ?? [];
    if (id && Number(id) === caida) return respuesta(500, {});
    const items = id ? (traen[Number(id)] ?? []) : [];
    return { items, total: items.length };
  }, organizaciones);
  render(<MiWatchlistPage />, { wrapper: conProveedores() });
  return api;
}

const pulsar = async (name: string | RegExp) => fireEvent.click(await screen.findByRole("button", { name }));
const mesa = () => screen.findByRole("region", { name: "Por mirar" });
const enLaMesa = async () => within(await mesa()).getAllByRole("heading", { level: 2 })[0];
const abiertas = () =>
  within(screen.getByRole("region", { name: "Resultados de tus reglas" })).getAllByRole("listitem");

beforeEach(() => irA("/mi-watchlist"));

describe("El primer día", () => {
  it("sin nada que sugerir, lo primero es escribir qué vigilar, y no se puede salir de ahí", async () => {
    montar();
    expect(await screen.findByRole("heading", { name: /Dinos qué vigilar\./ })).toBeInTheDocument();
    expect(screen.getByLabelText("Escríbelo con tus palabras")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancelar" })).toBeNull();
  });

  it("con el ámbito de la empresa puesto, se enciende todo de una vez y nace activo", async () => {
    const api = montar({
      sugeridas: [reglaSoloPalabra({ id: 0, nombre: null, match_count: 12 }), { ...NUBE, id: 0, active: false }],
    });
    await pulsar("Encender las 2 de tu ámbito");
    await waitFor(() => expect(escrituras(api)).toHaveLength(2));
    expect(escrituras(api).map(([metodo, , cuerpo]) => [metodo, cuerpo.nombre, cuerpo.active])).toEqual([
      ["POST", "SAP", true],
      ["POST", "Nube", true],
    ]);
  });

  it("cada sugerida dice cuántas hay y se enciende por separado", async () => {
    const api = montar({ sugeridas: [{ ...SAP, match_count: 12 }, NUBE] });
    const placas = within(await screen.findByRole("list", { name: "Tus reglas" })).getAllByRole("listitem");
    expect(placas.map((placa) => placa.textContent)).toEqual([
      expect.stringMatching(/^12abiertas de SAP/),
      expect.stringMatching(/^1abierta de Nube/),
    ]);
    await pulsar("Encender Nube");
    await waitFor(() => expect(escrituras(api)).toHaveLength(1));
    expect(escrituras(api)[0][2]).toMatchObject({ nombre: "Nube", keyword: "nube" });
  });

  it("si algo que sigues ha cambiado, se dice también sin ninguna regla", async () => {
    montar({ cambios: [ADJUDICADA] });
    expect(await screen.findByText("1 cambio en lo que sigues desde el 28 dic.")).toBeInTheDocument();
  });
});

describe("El foco, cuando el botón pulsado se va", () => {
  const nuevaRegla = () => screen.getByRole("button", { name: "Nueva regla" });

  it("al encender lo sugerido pasa a «Nueva regla»", async () => {
    montar({ sugeridas: [SAP, NUBE] });
    await pulsar("Encender las 2 de tu ámbito");
    await waitFor(() => expect(nuevaRegla()).toHaveFocus());
  });

  it("al borrar una regla también y, si era la última, pasa a la frase", async () => {
    montar({ reglas: [SAP, NUBE] });
    for (const nombre of [/de\s*SAP/, /de\s*Nube/]) {
      await pulsar(nombre);
      await pulsar("Eliminar regla");
      await pulsar("Sí, eliminar");
      if (String(nombre).includes("SAP")) await waitFor(() => expect(nuevaRegla()).toHaveFocus());
    }
    await waitFor(() => expect(screen.getByLabelText("Escríbelo con tus palabras")).toHaveFocus());
  });

  it("al cerrar el formulario por campos vuelve a «Nueva regla»", async () => {
    montar({ reglas: [SAP] });
    await pulsar("Nueva regla");
    await pulsar(/^Rellenar por campos/);
    await pulsar("Cerrar");
    expect(nuevaRegla()).toHaveFocus();
  });
});

describe("Cambiar una regla", () => {
  it("el segundo cambio no espera a lo que vence, que puede tardar", async () => {
    const api = montar({ reglas: [SAP, NUBE], vencen: new Promise(() => {}) });
    fireEvent.click(await screen.findByRole("switch", { name: "Avisos de SAP" }));
    fireEvent.click(screen.getByRole("switch", { name: "Avisos de Nube" }));
    await waitFor(() => expect(escrituras(api)).toHaveLength(2));
  });

  it("guardar la hoja no vuelve a encender lo que se pausó justo antes de abrirla", async () => {
    const api = montar({ reglas: [SAP] });
    await pulsar(/de\s*SAP/);
    fireEvent.click(screen.getAllByRole("switch", { name: "Avisos de SAP" }).at(-1)!);
    // Sin esperar a la respuesta: la hoja se abre con la regla aún encendida.
    fireEvent.click(screen.getByRole("button", { name: "Editar regla" }));
    await waitFor(() => expect(escrituras(api)).toHaveLength(1));
    await pulsar("Guardar cambios");
    await waitFor(() => expect(escrituras(api)).toHaveLength(2));
    expect(escrituras(api)[1][2]).toMatchObject({ keyword: "SAP", active: false });
  });
});

describe("Con reglas", () => {
  it("dice cuántas esperan y, al repasarlas, lleva a la que antes cierra", async () => {
    montar({
      reglas: [SAP, NUBE],
      traen: {
        1: [licitacion("A"), licitacion("B", { fecha_limite: dentroDe(3) })],
        2: [licitacion("C", { fecha_publicacion: dentroDe(-40) })],
      },
    });
    expect(await screen.findByRole("heading", { name: /2 por mirar\./ })).toBeInTheDocument();
    await pulsar("Repasar las 2");
    expect(await mesa()).toHaveFocus();
    expect(await enLaMesa()).toHaveTextContent("Expediente B");
    expect(within(await mesa()).getByText("1 de 2 por mirar")).toBeInTheDocument();
    // La de hace 40 días no espera, pero sigue en la lista de abiertas.
    expect(abiertas()).toHaveLength(3);
  });

  it.each([
    ["en todas", false],
    ["en una regla a solas", true],
  ])("descartar pasa a la siguiente y, con la última, dice que está todo mirado: %s", async (_donde, aSolas) => {
    montar({ reglas: [SAP], traen: { 1: [licitacion("A"), licitacion("B", { fecha_limite: null })] } });
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    if (aSolas) await pulsar(/de\s*SAP/);
    fireEvent.click(within(await mesa()).getByRole("button", { name: "Descartar" }));
    await waitFor(async () => expect(await enLaMesa()).toHaveTextContent("Expediente B"));
    fireEvent.click(within(await mesa()).getByRole("button", { name: "Descartar" }));
    // El botón pulsado se va con la ficha: el foco no puede caer en `body`.
    await waitFor(() => expect(screen.getByRole("heading", { name: "Todo mirado" })).toHaveFocus());
    expect(screen.queryByRole("button", { name: /^Repasar|^Mirarla/ })).toBeNull();
    expect(screen.getByText("No queda nada por revisar")).toBeInTheDocument();
  });

  it("posponer la quita una semana y pasa a la siguiente", async () => {
    const api = montar({
      reglas: [SAP],
      traen: {
        1: [licitacion("A"), licitacion("B", { fecha_limite: dentroDe(20) }), licitacion("C")],
      },
      pospuestas: [pospuesta("C", dentroDe(3))],
    });
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    expect(screen.getByText(/1 descartada o pospuesta/)).toBeInTheDocument();
    fireEvent.click(within(await mesa()).getByRole("button", { name: "Posponer 7 días" }));
    await waitFor(async () => expect(await enLaMesa()).toHaveTextContent("Expediente B"));
    expect(escrituras(api)[0][2]).toMatchObject({ id_externo: "A", accion: "posponer", dias: 7 });
  });

  it("sin margen para volver no se ofrece posponer", async () => {
    montar({ reglas: [SAP], traen: { 1: [licitacion("A", { fecha_limite: dentroDe(5) })] } });
    await enLaMesa();
    expect(within(await mesa()).getByRole("button", { name: "Descartar" })).toBeInTheDocument();
    expect(within(await mesa()).queryByRole("button", { name: /^Posponer/ })).toBeNull();
  });

  it("lo pospuesto vuelve a la mesa cuando se cumple su plazo, salvo si se deshizo", async () => {
    const deAntes = { fecha_publicacion: dentroDe(-40) };
    montar({
      reglas: [SAP],
      traen: { 1: [licitacion("A", deAntes), licitacion("B", deAntes)] },
      pospuestas: [pospuesta("A", dentroDe(-1)), pospuesta("B", dentroDe(-1), { restaurado_at: dentroDe(-8) })],
    });
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    expect(within(await mesa()).getByText("Por mirar")).toBeInTheDocument();
    expect(within(await mesa()).getByText("De vuelta desde")).toBeInTheDocument();
  });

  it.each([
    ["posponer", dentroDe(7)],
    ["descartar", null],
  ])("deshacer al %s algo que ya había vuelto no lo saca de la mesa", async (accion, hasta) => {
    // La API escribe la segunda decisión en la fila de la primera, y deshacerla la cierra.
    const deshecha = { accion, hasta, vigente: false, restaurado_at: dentroDe(0) };
    montar({
      reglas: [SAP],
      traen: { 1: [licitacion("A", { fecha_publicacion: dentroDe(-40) })] },
      pospuestas: [pospuesta("A", dentroDe(-1), deshecha)],
    });
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    expect(within(await mesa()).getByText("Por mirar")).toBeInTheDocument();
  });

  it("lo que llega tarde se pone sobre la mesa, y dice cuándo llegó", async () => {
    const tarde = { fecha_publicacion: dentroDe(-40), primera_extraccion: dentroDe(-1) };
    montar({ reglas: [SAP], traen: { 1: [licitacion("A", tarde)] } });
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    expect(within(await mesa()).getByText("Llegada a Outvey")).toBeInTheDocument();
  });

  it("sin nada nuevo lo dice, sin felicitar por mirarlo; con una regla a solas, ni eso", async () => {
    montar({ reglas: [SAP], traen: { 1: [licitacion("A", { fecha_publicacion: dentroDe(-40) })] } });
    expect(await screen.findByRole("heading", { name: "Nada nuevo por mirar" })).toBeInTheDocument();
    await pulsar(/de\s*SAP/);
    expect(screen.queryByRole("heading", { name: "Nada nuevo por mirar" })).toBeNull();
  });

  it("con una regla sin responder no se cuenta lo que falta, pero lo que hay se mira", async () => {
    montar({ reglas: [SAP, NUBE], traen: { 1: [licitacion("A")] }, caida: 2 });
    expect(await screen.findByText(/Una de tus reglas no respondió/)).toBeInTheDocument();
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    expect(screen.queryByText(/por mirar\./)).toBeNull();
    expect(screen.queryByRole("button", { name: /^Repasar|^Mirarla/ })).toBeNull();
  });

  it("si lo que hay ya está en juego, no queda nada por mirar", async () => {
    montar({ reglas: [SAP], traen: { 1: [licitacion("A")] }, enJuego: [{ id: "7", licitacion_id: "A" }] });
    expect(await screen.findByRole("heading", { name: /Nada nuevo por mirar\./ })).toBeInTheDocument();
    expect(within(await mesa()).getByRole("button", { name: "Vigilar algo más" })).toBeInTheDocument();
    expect(within(abiertas()[0]).getByRole("link", { name: /^En juego/ })).toHaveAttribute("href", "/oportunidades/7");
  });

  it("pulsar una regla deja la pantalla en lo suyo, con su ficha, y se vuelve a todas", async () => {
    montar({ reglas: [SAP, NUBE], traen: { 1: [licitacion("A")], 2: [licitacion("C"), licitacion("D")] } });
    await waitFor(() => expect(abiertas()).toHaveLength(3));
    const placa = screen.getByRole("button", { name: /de\s*Nube/ });
    fireEvent.click(placa);
    expect(placa).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { name: "Nube: 2 abiertas" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Eliminar regla" })).toBeInTheDocument();
    await pulsar("Todas las reglas");
    expect(abiertas()).toHaveLength(3);
    expect(screen.queryByRole("button", { name: "Eliminar regla" })).toBeNull();
    // El botón se va con la ficha: el foco vuelve a la placa.
    expect(placa).toHaveFocus();
  });

  it("un punto de otra regla sale de la que se mira a solas y lo pone sobre la mesa", async () => {
    montar({ reglas: [SAP, NUBE], traen: { 1: [licitacion("A")], 2: [licitacion("C")] } });
    await waitFor(() => expect(abiertas()).toHaveLength(2));
    await pulsar(/de\s*Nube/);
    const punto = screen.getAllByRole("button", { hidden: true }).find((b) => /^Órgano A/.test(b.textContent!));
    fireEvent.click(punto!);
    expect(await enLaMesa()).toHaveTextContent("Expediente A");
    expect(abiertas()).toHaveLength(2);
  });

  it("si algo que sigues ha cambiado, lo dice y lleva a Favoritos", async () => {
    montar({ reglas: [SAP], cambios: [ADJUDICADA] });
    expect(await screen.findByText("1 cambio en lo que sigues desde el 28 dic.")).toBeInTheDocument();
    await pulsar("Ver el cambio");
    expect(screen.getByRole("tab", { name: /^Favoritos/ })).toHaveFocus();
    expect(screen.getByRole("tab", { name: /^Favoritos/ })).toHaveAttribute("aria-selected", "true");
  });

  it("lo que mueve el equipo se pide para su organización y, dado por visto, se va", async () => {
    // Sin ella la API mira la personal, y lo del equipo no sale.
    const api = montar({
      cambios: [{ ...ADJUDICADA, subtipo: "pursuit" }],
      organizaciones: [
        { id: 7, name: "Equipo", role: "owner", is_personal: false, created_at: "2026-01-01T00:00:00Z" },
      ],
    });
    // Puede no ser nada que sigas: se dice de quién es, aquí y en Favoritos.
    expect(await screen.findByText("1 cambio de tu equipo desde el 28 dic.")).toBeInTheDocument();
    await pulsar("Ver el cambio");
    expect(await screen.findByRole("heading", { name: /1 cambio de tu equipo desde el 28 dic\./ })).toBeInTheDocument();
    const visto = await screen.findByRole("button", { name: "Marcar todo visto" });
    expect(screen.getByRole("region", { name: "Cambios" })).toContainElement(visto);
    act(() => visto.focus());
    fireEvent.click(visto);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Cambios" })).toBeNull());
    expect(pedidas(api, "/desde-mi-ultima-visita")).toEqual([
      "GET /api/v1/analytics/resumen/desde-mi-ultima-visita?organization_id=7",
      "POST /api/v1/analytics/resumen/desde-mi-ultima-visita/visto",
      "GET /api/v1/analytics/resumen/desde-mi-ultima-visita?organization_id=7",
    ]);
    // Ni el apartado ni una lista: el foco se queda en la pestaña.
    expect(screen.getByRole("tab", { name: /^Favoritos/ })).toHaveFocus();
  });

  it("si todas están en pausa lo dice, y no enseña resultados que nadie busca", async () => {
    const api = montar({ reglas: [{ ...SAP, active: false }] });
    expect(await screen.findByRole("heading", { name: /Nadie vigila ahora\./ })).toBeInTheDocument();
    expect(screen.getByText(/no te llegan avisos ni el resumen diario/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Resultados de tus reglas" })).toBeNull();
    fireEvent.click(screen.getByRole("switch", { name: "Avisos de SAP" }));
    await waitFor(() => expect(escrituras(api)[0]?.[2]).toMatchObject({ keyword: "SAP", active: true }));
  });

  it("si una regla no trae nada, no se inventa un «todo mirado»", async () => {
    montar({ reglas: [SAP] });
    expect(await screen.findByText(/Ninguna licitación abierta coincide/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Por mirar" })).toBeNull();
    expect(screen.queryByText(/en lo que sigues/)).toBeNull();
  });
});

describe("En el horizonte", () => {
  const contrato = (n: number) => ({
    licitacion_id: `V${n}`,
    titulo: `Contrato ${n}`,
    organo: "Diputación",
    fecha_fin: "2027-03-31",
    fecha_fin_origen: n === 1 ? "duracion" : "fecha_fin_publicada",
    empresas: n === 1 ? ["Indra", "Ayesa"] : [],
    importe_adjudicado: n === 1 ? 90000 : null,
  });

  it("enseña cuatro de los que vencen, quién los tiene y si la fecha es calculada", async () => {
    montar({ reglas: [SAP], vencen: { items: [1, 2, 3, 4, 5].map(contrato), total: 5 } });
    const horizonte = within(await screen.findByRole("region", { name: "Contratos que vencen" }));
    expect(
      horizonte.getByText(/^5 contratos de tus reglas vencen en doce meses y pueden volver a salir/),
    ).toBeInTheDocument();
    const [primero, segundo] = horizonte.getAllByRole("listitem");
    expect(primero).toHaveTextContent(/Lo tienen Indra, Ayesa, por 90.*sin IVA/);
    expect(primero).toHaveTextContent(/calculada|estimada/);
    expect(segundo).toHaveTextContent("Sin adjudicatario publicado");
    fireEvent.click(horizonte.getByRole("button", { name: "Ver los 5" }));
    expect(horizonte.getAllByRole("listitem")).toHaveLength(5);
  });

  it("sin ninguno no ocupa sitio", async () => {
    montar({ reglas: [SAP] });
    await screen.findByText(/Ninguna licitación abierta coincide/);
    expect(screen.queryByText("En el horizonte")).toBeNull();
  });
});
