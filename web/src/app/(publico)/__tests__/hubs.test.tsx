import type { ReactElement } from "react";
import type { Metadata } from "next";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

/**
 * Los tres hubs públicos (comunidad, CPV y órgano). Cada uno lo sirven dos
 * rutas: la página 1 y la interna a la que el proxy reescribe `?p=N`
 * (`hub-paginado/…/[pagina]`). Ninguna lee la query, que es lo que las deja en
 * la caché ISR (`lib/paginacion-hubs.ts`).
 */
vi.mock("@/lib/publico-api", () => ({ obtenerHubs: vi.fn(), listarLicitaciones: vi.fn() }));
vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));
vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));

const { obtenerHubs, listarLicitaciones } = await import("@/lib/publico-api");
const ccaa = await import("../licitaciones/[ccaa]/page");
const ccaaPaginada = await import("../hub-paginado/licitaciones/[ccaa]/[pagina]/page");
const cpv = await import("../cpv/[codigo]/page");
const cpvPaginada = await import("../hub-paginado/cpv/[codigo]/[pagina]/page");
const organo = await import("../licitaciones/organo/[slug]/page");
const organoPaginada = await import("../hub-paginado/licitaciones/organo/[slug]/[pagina]/page");

const pedir = <P,>(params: P) => ({ params: Promise.resolve(params) });

interface Ruta<P> {
  default: (props: { params: Promise<P> }) => Promise<ReactElement>;
  generateMetadata: (props: { params: Promise<P> }) => Promise<Metadata>;
  generateStaticParams: () => Promise<unknown[]>;
  revalidate: number;
}

/** El hub de `params`: sin número, su página 1; con él, la página interna. */
function hub<P extends object>(primera: Ruta<P>, paginada: Ruta<P & { pagina: string }>, params: P) {
  return {
    rutas: [primera, paginada],
    pagina: (pagina?: string) =>
      pagina ? paginada.default(pedir({ ...params, pagina })) : primera.default(pedir(params)),
    metadatos: (pagina?: string) =>
      pagina ? paginada.generateMetadata(pedir({ ...params, pagina })) : primera.generateMetadata(pedir(params)),
  };
}

const HUBS = [
  {
    nombre: "por comunidad",
    ...hub(ccaa, ccaaPaginada, { ccaa: "andalucia" }),
    url: "/licitaciones/andalucia",
    filtro: { ccaa: "andalucia" },
    // El nombre lo da el anuncio: el slug ha perdido la tilde.
    titulo: "Licitaciones de tecnología en Andalucía",
  },
  {
    nombre: "por CPV",
    ...hub(cpv, cpvPaginada, { codigo: "72222300" }),
    url: "/cpv/72222300",
    filtro: { cpv: "72222300" },
    titulo: "Licitaciones CPV 72222300",
  },
  {
    nombre: "por órgano",
    ...hub(organo, organoPaginada, { slug: "consejeria-de-sanidad" }),
    url: "/licitaciones/organo/consejeria-de-sanidad",
    filtro: { organo: "consejeria-de-sanidad" },
    // El nombre lo da el backend: nunca se adivina desde el slug.
    titulo: "Licitaciones de Consejería de Sanidad",
  },
];

/** La API contesta con un listado de `total` anuncios, del que devuelve una fila. */
function conListado(total: number, organo_contratacion?: string, en_plazo?: boolean) {
  const fila = { ref: "r1", titulo: "Soporte de la plataforma", fuente: "placsp", ccaa: "Andalucía" };
  vi.mocked(listarLicitaciones).mockResolvedValue({
    items: [{ ...fila, organo_contratacion, en_plazo }],
    total,
  } as Awaited<ReturnType<typeof listarLicitaciones>>);
}

/** La API contesta con un anuncio por cada `[cpv, cpv_nombre]`. */
function conCpvs(...cpvs: [cpv: string, cpv_nombre: string | null][]) {
  const items = cpvs.map(([cpv, cpv_nombre], i) => ({
    ref: `r${i}`,
    titulo: "Soporte",
    fuente: "ted",
    cpv,
    cpv_nombre,
  }));
  vi.mocked(listarLicitaciones).mockResolvedValue({ items, total: items.length } as Awaited<
    ReturnType<typeof listarLicitaciones>
  >);
}

const enlace = (name: string) => screen.queryByRole("link", { name });

beforeEach(() => {
  conListado(250);
  vi.mocked(obtenerHubs).mockResolvedValue({
    ccaa: [{ slug: "andalucia", nombre: "Andalucía", total: 250, en_plazo: 34 }],
    cpv: [{ codigo: "72222300", nombre: "Servicios de TI", total: 250, en_plazo: 34 }],
    organo: [{ slug: "consejeria-de-sanidad", nombre: "Consejería de Sanidad", total: 250, en_plazo: 34 }],
  });
});

describe.each(HUBS)("hub $nombre", ({ url, filtro, titulo, rutas, pagina, metadatos }) => {
  it("la página 1 pide el primer tramo y solo enlaza hacia delante", async () => {
    render(await pagina());

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(titulo);
    expect(listarLicitaciones).toHaveBeenCalledWith({ ...filtro, limit: 50, offset: 0 });
    expect(enlace("Anterior")).toBeNull();
    expect(enlace("Siguiente")).toHaveAttribute("href", `${url}?p=2`);
    expect(enlace("Siguiente")).toHaveAttribute("rel", "next");
  });

  it("la cabecera dice cuántas admiten ofertas y cuántas hay contando las cerradas", async () => {
    render(await pagina());

    expect(screen.getByText("34").parentElement).toHaveTextContent(
      "34 en plazo · 250 en total, contando las ya cerradas",
    );
  });

  it("si el índice no trae el recuento, la cabecera solo da el total", async () => {
    vi.mocked(obtenerHubs).mockResolvedValue({
      ccaa: [],
      cpv: [],
      organo: [{ slug: "consejeria-de-sanidad", nombre: "Consejería de Sanidad", total: 250 }],
    });
    render(await pagina());

    expect(screen.getByText("250").parentElement).toHaveTextContent(/^250 en total, contando las ya cerradas$/);
  });

  it("la página 3 pide su tramo y enlaza a sus vecinas por la URL pública", async () => {
    render(await pagina("3"));

    expect(listarLicitaciones).toHaveBeenCalledWith({ ...filtro, limit: 50, offset: 100 });
    expect(enlace("Anterior")).toHaveAttribute("href", `${url}?p=2`);
    expect(enlace("Anterior")).toHaveAttribute("rel", "prev");
    expect(enlace("Siguiente")).toHaveAttribute("href", `${url}?p=4`);
    expect(enlace("Siguiente")).toHaveAttribute("rel", "next");
    expect(screen.getByRole("link", { current: "page" })).toHaveTextContent("3");
    // Ningún enlace de la página delata la ruta interna.
    expect(document.querySelector('a[href*="hub-paginado"]')).toBeNull();
  });

  it("la última página solo enlaza hacia atrás, y a la 1 sin ?p=1, que sería contenido duplicado", async () => {
    conListado(60); // la última, a medio llenar
    render(await pagina("2"));

    expect(enlace("Anterior")).toHaveAttribute("href", url);
    expect(enlace("Siguiente")).toBeNull();
  });

  it("las dos rutas publican los mismos metadatos salvo canonical y og:url, que son su URL pública", async () => {
    const [uno, tres] = [await metadatos(), await metadatos("3")];

    expect(uno).toMatchObject({ title: titulo, alternates: { canonical: url }, openGraph: { url } });
    const urlTres = `${url}?p=3`;
    expect(tres).toEqual({ ...uno, alternates: { canonical: urlTres }, openGraph: { ...uno.openGraph, url: urlTres } });
  });

  it("sin licitaciones, o más allá de la última página, es un 404", async () => {
    vi.mocked(listarLicitaciones).mockResolvedValue({ items: [], total: 0 });
    await expect(pagina()).rejects.toThrow("NEXT_NOT_FOUND");
    // Más allá de la última, la API da el total y ninguna fila.
    vi.mocked(listarLicitaciones).mockResolvedValue({ items: [], total: 160 });
    await expect(pagina("5")).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it.each(["1", "0", "02", "-3", "2.5", "abc", "1e+21", "9007199254740993"])(
    "un segmento %j, que el proxy nunca escribe, es un 404 sin preguntar a la API",
    async (segmento) => {
      await expect(pagina(segmento)).rejects.toThrow("NEXT_NOT_FOUND");
      await expect(metadatos(segmento)).rejects.toThrow("NEXT_NOT_FOUND");
      expect(obtenerHubs).not.toHaveBeenCalled();
      expect(listarLicitaciones).not.toHaveBeenCalled();
    },
  );

  it("ninguna de las dos rutas se genera en el build y ambas se revalidan cada hora", async () => {
    // Sin `generateStaticParams`, aunque sea vacía, la ruta se renderizaría en cada petición.
    for (const ruta of rutas) {
      expect(await ruta.generateStaticParams()).toEqual([]);
      expect(ruta.revalidate).toBe(3600);
    }
  });
});

it("el hub sin comunidad titula con lo que es, no con el slug", async () => {
  const meta = await ccaa.generateMetadata(pedir({ ccaa: "sin-comunidad" }));
  expect(meta.title).toBe("Licitaciones de tecnología en sin comunidad autónoma asignada");
});

it("el hub CPV también acepta un prefijo: la división entera", async () => {
  render(await cpv.default(pedir({ codigo: "72" })));
  expect(listarLicitaciones).toHaveBeenCalledWith({ cpv: "72", limit: 50, offset: 0 });
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(
    "Licitaciones CPV\u00a072: servicios de tecnologías de la información",
  );
});

it.each([
  ["un prefijo intermedio, aunque sus anuncios sí tengan nombre", "722", "72253200", "Servicios de asistencia"],
  ["un código fuera del vocabulario", "72222309", "72222309", null],
  ["un código cuyo único anuncio acaba de cambiar de CPV", "72222300", "48820000", "Servidores"],
])("el hub CPV de %s no toma un nombre ajeno: dice su división", async (_caso, codigo, cpvAnuncio, cpv_nombre) => {
  conCpvs([cpvAnuncio, cpv_nombre]);
  render(await cpv.default(pedir({ codigo })));

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(`Licitaciones CPV\u00a0${codigo}`);
  expect(screen.getByText("servicios de tecnologías de la información").parentElement).toHaveTextContent(
    `CPV ${codigo} (división 72, servicios de tecnologías de la información), publicados`,
  );
});

it("el hub CPV sin página no rompe al pedir sus metadatos", async () => {
  expect(await cpv.generateMetadata(pedir({ codigo: "abc" }))).toEqual({});
  vi.mocked(listarLicitaciones).mockResolvedValue({ items: [], total: 0 });
  expect(await cpv.generateMetadata(pedir({ codigo: "48820000" }))).toEqual({});
});

it.each([
  [
    "uno que cabe, entero",
    "Servidores",
    "Licitaciones CPV 48820000: Servidores",
    "Concursos públicos con código CPV 48820000 — Servidores. Objeto, órgano de contratación, presupuesto y plazos.",
  ],
  [
    "uno largo, recortado en el título y omitido en la descripción",
    "Paquetes de software de creación de documentos, dibujo, tratamiento de imágenes, planificación y productividad",
    "Licitaciones CPV 48820000: Paquetes de software de…",
    "Concursos públicos con código CPV 48820000: objeto, órgano de contratación, presupuesto y plazos.",
  ],
])("el hub CPV lleva el nombre del código que da la API: %s", async (_caso, cpv_nombre, title, description) => {
  // El primero ya cambió de CPV: el nombre es el del que lleva el código de la página.
  conCpvs(["72000000", "Servicios TI"], ["48820000-2", cpv_nombre]);
  const { pagina, metadatos } = hub(cpv, cpvPaginada, { codigo: "48820000" });
  render(await pagina());

  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(`Licitaciones CPV\u00a048820000: ${cpv_nombre}`);
  expect(await metadatos()).toMatchObject({ title, description });
});

it.each([
  ["un código CPV malformado", hub(cpv, cpvPaginada, { codigo: "abc" })],
  ["un slug de órgano malformado", hub(organo, organoPaginada, { slug: "Con Espacios" })],
])("%s es un 404 sin preguntar a la API, en las dos rutas", async (_caso, { pagina }) => {
  await expect(pagina()).rejects.toThrow("NEXT_NOT_FOUND");
  await expect(pagina("2")).rejects.toThrow("NEXT_NOT_FOUND");
  expect(obtenerHubs).not.toHaveBeenCalled();
  expect(listarLicitaciones).not.toHaveBeenCalled();
});

it("un órgano bajo el umbral del índice titula con el nombre de su anuncio", async () => {
  conListado(1, "Ayuntamiento de Sepúlveda", false);
  const { pagina, metadatos } = hub(organo, organoPaginada, { slug: "ayuntamiento-de-sepulveda" });
  render(await pagina());

  // Cabe entero en la página, así que el recuento sale de sus filas.
  expect(screen.getByText("0").parentElement).toHaveTextContent("0 en plazo · 1 en total, contando las ya cerradas");
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Licitaciones de Ayuntamiento de Sepúlveda");
  expect((await metadatos()).alternates?.canonical).toBe("/licitaciones/organo/ayuntamiento-de-sepulveda");
});
