/**
 * CU-23. Los dibujos de una respuesta: lo que se pulsa o se mueve en ellos, lo que pide cada cosa y
 * qué queda si el dibujo no llega. La red va doblada; las medidas las prueban `criba` y `dibujos-lib`.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/hooks/use-pursuits", () => ({ useLicitacionesConPursuit: () => ({ data: new Map() }) }));
vi.mock("@/hooks/use-abrir-oportunidad", () => ({ useAbrirOportunidad: () => ({ abrir: vi.fn(), abriendo: false }) }));
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => <button type="button">Seguir</button> }));
const pantalla = vi.hoisted(() => ({ ancha: true }));
vi.mock("@/hooks/use-media-query", () => ({ useMediaQuery: () => pantalla.ancha }));
vi.mock("@/hooks/use-meta-filters", () => ({
  useMetaFilters: () => ({ data: { procedimiento: [{ codigo: "9", etiqueta: "Negociado", descripcion: null }] } }),
}));
const { fetchWithAuth, apiGet } = vi.hoisted(() => ({ fetchWithAuth: vi.fn(), apiGet: vi.fn() }));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
  apiGet,
}));

import { conProveedores } from "@/test/proveedores";
import { DunasTecnologia } from "../_components/dunas-tecnologia";
import { InvestigadorRespuesta } from "../_components/investigador-respuesta";
import { InvestigadorResults } from "../_components/investigador-results";
import type { Respuesta } from "../_hooks/use-preguntas";
import type { Criba } from "../_lib/criba";
import { compactar, type Contrato, type Ficha } from "../_lib/ficha";
import { contrato, fichaLeida, paginasPliego, preguntas, punto, respuesta, resultado } from "./datos";

const CRIBA = "/api/v1/investigador/criba";
const PREGUNTAR = "/api/v1/investigador/preguntar";

/** Lo que se dibuja, o un fallo; y los contratos de una parte de la respuesta. */
let dibujo: Partial<Criba> | Error;
let suyos: Contrato[];

const pedido = (ruta: string): Record<string, unknown>[] =>
  fetchWithAuth.mock.calls.filter(([r]) => r === ruta).map(([, init]) => JSON.parse((init as { body: string }).body));

type Estado = Parameters<typeof preguntas>[0];

function responder(ficha: Ficha, extra: Partial<Respuesta>, contratos: Contrato[] = [], estado: Estado = {}) {
  const corregir = vi.fn();
  const ver = (ficha: Ficha, extra: Partial<Respuesta>, contratos: Contrato[] = [], estado: Estado = {}) => {
    const p = preguntas({
      ficha,
      respuesta: respuesta({ ficha: fichaLeida(ficha), ...extra }),
      contratos,
      // Como la conversación: a la dirección solo va lo que se pidió.
      corregir: (nueva) => corregir(compactar(nueva)),
      ...estado,
    });
    return <InvestigadorRespuesta preguntas={p} seleccion={[]} seleccionLlena={false} onAlternar={vi.fn()} />;
  };
  const vista = render(ver(ficha, extra, contratos, estado), { wrapper: conProveedores() });
  return { corregir, rerender: (...otra: Parameters<typeof ver>) => vista.rerender(ver(...otra)) };
}

const texto = (elemento: HTMLElement) => elemento.textContent!.replace(/\u00a0/g, " ").trim();
const titular = () => texto(screen.getByRole("heading", { level: 2 }));
const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const pulsar = (name: string | RegExp) => fireEvent.click(boton(name));

/** Arrastra un límite, sin soltarlo. jsdom no maqueta: el ancho y la captura del puntero se ponen a mano. */
function arrastrar(deslizador: HTMLElement, [desde, hasta]: [number, number]): () => void {
  const raiz = deslizador.parentElement!.closest<HTMLElement>("[data-orientation]")!;
  vi.spyOn(raiz, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 590, 44));
  vi.spyOn(raiz, "setPointerCapture").mockImplementation(() => {});
  vi.spyOn(raiz, "releasePointerCapture").mockImplementation(() => {});
  vi.spyOn(raiz, "hasPointerCapture").mockReturnValue(true);
  fireEvent.pointerDown(raiz, { clientX: desde, pointerId: 1 });
  fireEvent.pointerMove(raiz, { clientX: hasta, pointerId: 1 });
  return () => fireEvent.pointerUp(raiz, { clientX: hasta, pointerId: 1 });
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-31T10:00:00") });
  pantalla.ancha = true;
  dibujo = {};
  suyos = [contrato()];
  fetchWithAuth.mockImplementation((ruta: string) => {
    if (ruta === PREGUNTAR) return Promise.resolve(respuesta({ total: suyos.length, contratos: suyos }));
    return dibujo instanceof Error
      ? Promise.reject(dibujo)
      : Promise.resolve({ cada: 1, total_puntos: dibujo.puntos?.length ?? 0, ...dibujo });
  });
});
afterEach(() => void fetchWithAuth.mockReset());

describe("la criba de un listado", () => {
  const FICHA: Ficha = { tecnologias: ["SAP"], baja_min: 40 };
  const BAJAS = [12, 26.4, 33, 41].map((baja_pct, i) =>
    punto({ id_externo: `P${i}`, titulo: `Contrato ${i}`, baja_pct }),
  );
  const SECTORES: Criba["sectores"] = [
    { sector: "sanidad", contratos: 300, cumplen: 0 },
    { sector: "defensa", contratos: 64, cumplen: 1 },
    { sector: null, contratos: 7, cumplen: 0 },
  ];

  it("pide el dibujo de esa ficha y lo que deja cada filtro, y dice sobre cuántos se miró la baja", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES, pasos: [371] };
    responder(FICHA, { total: 1 }, [contrato()]);
    await screen.findByRole("group", { name: "Contratos por sector" });
    expect(pedido(CRIBA)).toEqual([{ ficha: FICHA, pasos: [{ tecnologias: ["SAP"] }] }]);
    expect(titular()).toBe("Uno cumple las dos.");
    expect(
      screen.getByText("De 371 contratos que cumplen lo demás, 4 tienen una baja que se puede comprobar."),
    ).toBeInTheDocument();
  });

  it("sin el dibujo, la respuesta se ve igual", async () => {
    dibujo = new Error("x");
    responder(FICHA, { total: 1 }, [contrato()]);
    await waitFor(() => expect(pedido(CRIBA)).toHaveLength(1));
    expect(titular()).toBe("Uno cumple las dos.");
    expect(screen.getByRole("article")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Contratos por sector" })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("pulsar un montón pide solo ese sector; los organismos sin sector se ven, y no se pueden pedir", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder(FICHA, { total: 1 }, [contrato()]);
    const montones = within(await screen.findByRole("group", { name: "Contratos por sector" }));
    expect(montones.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "Defensa: 64 contratos, 1 cumple",
      "Sanidad: 300 contratos",
    ]);
    expect(montones.getByText(/^7/)).toBeInTheDocument();
    fireEvent.click(montones.getByRole("button", { name: /Defensa/ }));
    expect(p.corregir).toHaveBeenCalledWith({ ...FICHA, sector: "defensa" });
  });

  it("pulsar el montón que ya está puesto lo quita", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder({ ...FICHA, sector: "defensa" }, { total: 1 }, [contrato()]);
    const defensa = await screen.findByRole("button", { name: /^Defensa/ });
    expect(defensa).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(defensa);
    expect(p.corregir).toHaveBeenCalledWith(FICHA);
  });

  it("mover el límite cuenta en el dibujo; solo al soltarlo se pregunta", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder(FICHA, { total: 1 }, [contrato()]);
    const limite = await screen.findByRole("slider", { name: "Baja mínima" });
    expect(limite).toHaveAttribute("aria-valuetext", "Desde el 40%");

    // El ancho son 59 puntos: 250 cae en el 26 %.
    const soltar = arrastrar(limite, [390, 250]);
    expect(limite).toHaveAttribute("aria-valuenow", "26");
    expect(titular()).toBe("3 cumplen las dos.");
    expect(p.corregir).not.toHaveBeenCalled();
    soltar();
    expect(p.corregir).toHaveBeenCalledExactlyOnceWith({ ...FICHA, baja_min: 26 });
  });

  it("el límite también se mueve con el teclado, y varias flechas seguidas preguntan una vez", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder(FICHA, { total: 1 }, [contrato()]);
    const limite = await screen.findByRole("slider", { name: "Baja mínima" });
    // Dejarlo donde estaba no pregunta.
    arrastrar(limite, [390, 390])();
    expect(p.corregir).not.toHaveBeenCalled();
    for (const key of ["ArrowRight", "ArrowRight", "ArrowRight"]) fireEvent.keyDown(limite, { key });
    expect(limite).toHaveAttribute("aria-valuenow", "43");
    expect(p.corregir).not.toHaveBeenCalled();
    await waitFor(() => expect(p.corregir).toHaveBeenCalledExactlyOnceWith({ ...FICHA, baja_min: 43 }));
  });

  it.each([true, false])("el límite no pasa del máximo que también se pide (a lo ancho: %s)", async (ancha) => {
    pantalla.ancha = ancha;
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder({ ...FICHA, baja_min: 10, baja_max: 30.5 }, { total: 2 }, [contrato()]);
    const limite = await screen.findByRole("slider", { name: "Baja mínima" });
    fireEvent.keyDown(limite, { key: "End" });
    await waitFor(() => expect(p.corregir).toHaveBeenCalledWith({ ...FICHA, baja_min: 30, baja_max: 30.5 }));
  });

  it("un sector sin ninguno se ve puesto y con su cero, y se puede quitar", async () => {
    dibujo = { puntos: [], sectores: SECTORES };
    const sinNinguno = { ...FICHA, sector: "vivienda" } as const;
    const p = responder(sinNinguno, { total: 0 });
    const vivienda = await screen.findByRole("button", { name: "Vivienda: 0 contratos" });
    expect(vivienda).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(vivienda);
    expect(p.corregir).toHaveBeenCalledWith(FICHA);
  });

  it("y en estrecho, el desplegable no dice que sean todos", async () => {
    pantalla.ancha = false;
    dibujo = { puntos: [], sectores: SECTORES };
    responder({ ...FICHA, sector: "vivienda" }, { total: 0 });
    const sector = await screen.findByRole("combobox", { name: "Sector" });
    expect(sector).toHaveValue("vivienda");
    expect(within(sector).getByRole("option", { name: "Vivienda, 0" })).toBeInTheDocument();
  });

  it("lo que se corrige va sobre lo último que se pidió, aunque su respuesta no haya llegado", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder(FICHA, { total: 1 }, [contrato(), contrato({ id_externo: "B" })], {
      ficha: { ...FICHA, ccaa: ["Madrid"], orden: "importe" },
    });
    fireEvent.click(await screen.findByRole("button", { name: /^Defensa/ }));
    expect(p.corregir).toHaveBeenCalledWith({ ...FICHA, ccaa: ["Madrid"], orden: "importe", sector: "defensa" });
    expect(screen.getByRole("combobox", { name: /orden/i })).toHaveValue("importe");
  });

  it("del dibujo de la respuesta anterior no se dice ninguna cifra", async () => {
    dibujo = { puntos: BAJAS, sectores: SECTORES, pasos: [64, 9] };
    const { rerender } = responder(FICHA, { total: 1 }, [contrato()]);
    expect(await screen.findByText(/^De 371 contratos que cumplen lo demás/)).toBeInTheDocument();
    // El de la siguiente no llega nunca.
    fetchWithAuth.mockImplementation(() => new Promise(() => {}));
    rerender({ ...FICHA, tecnologias: ["ORACLE"] }, { total: 0 });
    expect(titular()).toMatch(/^Ninguno cumple las dos\./);
    expect(screen.getByRole("group", { name: "Contratos por sector" }).closest('[aria-busy="true"]')).not.toBeNull();
    expect(screen.queryByText(/que cumplen lo demás/)).toBeNull();
    expect(screen.queryByRole("heading", { name: "Si sueltas una condición" })).toBeNull();
  });

  it("con cero, dice cuánto faltó y qué soltar para que haya alguno", async () => {
    dibujo = { puntos: BAJAS.slice(0, 2), sectores: SECTORES, pasos: [64, 9] };
    const p = responder(FICHA, { cercanos: [contrato({ baja_pct: 26.4 })] });
    expect(await screen.findByRole("heading", { name: "Si sueltas una condición" })).toBeInTheDocument();
    expect(titular()).toMatch(/^Ninguno cumple las dos\.\s*Prueba a soltar una\.$/);
    expect(screen.getByText(/el que más se acerca sin dudas se quedó en el 26,4%/)).toBeInTheDocument();

    pulsar(/Quitar «SAP»\s*9 contratos/);
    expect(p.corregir).toHaveBeenLastCalledWith({ baja_min: 40 });
    pulsar(/Quitar «Baja: desde 40%»\s*64 contratos/);
    expect(p.corregir).toHaveBeenLastCalledWith({ tecnologias: ["SAP"] });
    pulsar(/Pedir una baja desde el 25%\s*1 contrato/);
    expect(p.corregir).toHaveBeenLastCalledWith({ ...FICHA, baja_min: 25 });
  });

  it("lo que se suelta se dice por su nombre, no por su código", async () => {
    dibujo = { sectores: SECTORES, pasos: [64, 9] };
    responder({ tecnologias: ["SAP"], procedimiento: ["9"] }, { total: 0 });
    expect(await screen.findByRole("button", { name: /Quitar «Procedimiento: Negociado»/ })).toBeInTheDocument();
  });

  it("si soltar uno no da ninguno, no lo propone", async () => {
    dibujo = { puntos: [], sectores: SECTORES, pasos: [0, 0] };
    responder(FICHA, { total: 0 });
    await screen.findByRole("group", { name: "Contratos por sector" });
    expect(titular()).toBe("Ninguno cumple las dos.");
  });

  it("sin pedir una baja, lo que cumple cae en un montón y no hay límite que mover", async () => {
    dibujo = { puntos: [punto()], sectores: SECTORES };
    responder({ tecnologias: ["SAP"] }, { total: 371 }, [contrato()]);
    await screen.findByRole("group", { name: "Contratos por sector" });
    expect(screen.queryByRole("slider")).toBeNull();
    expect(titular()).toBe("371 contratos.");
  });

  it("en estrecho el sector se elige en un desplegable, y el límite sigue ahí", async () => {
    pantalla.ancha = false;
    dibujo = { puntos: BAJAS, sectores: SECTORES };
    const p = responder(FICHA, { total: 1 }, [contrato()]);
    const sector = await screen.findByRole("combobox", { name: "Sector" });
    expect(within(sector).getAllByRole("option").map(texto)).toEqual([
      "Todos los sectores, 371",
      "Defensa, 64",
      "Sanidad, 300",
    ]);
    fireEvent.change(sector, { target: { value: "sanidad" } });
    expect(p.corregir).toHaveBeenCalledWith({ ...FICHA, sector: "sanidad" });
    expect(screen.getByRole("slider", { name: "Baja mínima" })).toBeInTheDocument();
  });

  it("en estrecho, si arriba y abajo cada punto vale distinto, se dice cuánto en cada sitio", async () => {
    pantalla.ancha = false;
    dibujo = { puntos: BAJAS, sectores: [{ sector: "sanidad", contratos: 9000, cumplen: 1 }], cada: 2 };
    responder(FICHA, { total: 1 }, [contrato()]);
    expect(await screen.findByText(/^Arriba, cada punto son \d+ contratos/)).toBeInTheDocument();
    expect(screen.getByText(/^Abajo, cada punto son 2 contratos/)).toBeInTheDocument();
  });
});

describe("lo que vence", () => {
  const FICHA: Ficha = { tecnologias: ["ORACLE"], vence_desde: "2026-12-31", vence_hasta: "2027-03-31" };
  const VENCEN = [
    punto({ id_externo: "A", vence: "2027-01-15", importe: 200_000 }),
    punto({ id_externo: "B", vence: "2027-03-02", importe: 1_200_000 }),
    punto({ id_externo: "C", vence: "2027-05-20", importe: 50_000 }),
  ];
  const MESES: Criba["meses"] = [
    { mes: "2027-01", contratos: 1, importe: 200_000 },
    { mes: "2027-03", contratos: 1, importe: 1_200_000 },
    { mes: "2027-05", contratos: 1, importe: 50_000 },
  ];

  it("dice hasta cuándo, cuánto suman y qué mes pesa más", async () => {
    dibujo = { puntos: VENCEN, meses: MESES, importe_pedido: 1_400_000 };
    responder(FICHA, { total: 2 }, [contrato()]);
    await screen.findByRole("group", { name: "Contratos por mes" });
    expect(titular()).toMatch(/^2 contratos vencen\s*de aquí a marzo\.$/);
    expect(
      screen.getByText(/^Los que publican su importe suman 1,4 M ?€ adjudicados\. El mes más cargado es marzo: 1,2 M/),
    ).toBeInTheDocument();
  });

  it("no dice qué mes pesa más si de él solo entran unos días", async () => {
    dibujo = { puntos: VENCEN, meses: MESES, importe_pedido: 1_400_000 };
    responder({ ...FICHA, vence_hasta: "2027-03-15" }, { total: 2 }, [contrato()]);
    expect(await screen.findByText(/suman 1,4 M ?€ adjudicados\.$/)).toBeInTheDocument();
  });

  it("si la API no los manda todos, la suma es la suya y se dice cuáles se dibujan", async () => {
    dibujo = { puntos: VENCEN, meses: MESES, total_puntos: 900, importe_pedido: 88_000_000 };
    responder(FICHA, { total: 800 }, [contrato()]);
    expect(await screen.findByText(/suman 88 M/)).toBeInTheDocument();
    expect(screen.getByText("Dibujados, los 3 de mayor importe.")).toBeInTheDocument();
    // Al mover el límite no se puede volver a contar: sigue lo que respondió la API.
    arrastrar(screen.getByRole("slider", { name: "Hasta qué mes" }), [354, 590]);
    expect(titular()).toMatch(/^800 contratos vencen\s*de aquí a marzo\.$/);
  });

  it("sin la primera fecha entran los que ya vencieron, y lo que no cabe en el calendario se dice", async () => {
    dibujo = { puntos: VENCEN, meses: MESES };
    responder({ vence_hasta: "2037-12-31" }, { total: 9 }, [contrato()]);
    expect(await screen.findByText("El calendario llega hasta agosto de 2028; la lista sigue.")).toBeInTheDocument();
    expect(titular()).toMatch(/^9 contratos vencen\s*hasta el 31 dic 2037\.$/);
  });

  it("si todos los de esas fechas están en duda, lo dice", () => {
    responder(FICHA, { total: 0, total_dudosos: 2, dudosos: [contrato({ dudas: ["tecnologia_posible"] })] });
    expect(titular()).toMatch(/^Ninguno vence con seguridad de aquí a marzo\.\s*Dos están en duda\.$/);
  });

  it("pulsar un mes enseña solo sus contratos, sin cambiar la pregunta; otra vez, los de antes", async () => {
    dibujo = { puntos: VENCEN, meses: MESES };
    const p = responder(FICHA, { total: 2 }, [contrato({ titulo: "El de la respuesta" })]);
    const meses = within(await screen.findByRole("group", { name: "Contratos por mes" }));
    // Un mes sin contratos se ve, y no se abre.
    expect(meses.getByRole("button", { name: /feb/i })).toBeDisabled();

    suyos = [contrato({ id_externo: "B", titulo: "El de marzo" })];
    fireEvent.click(meses.getByRole("button", { name: /mar/i }));
    expect(await screen.findByRole("region", { name: "Vencen en marzo" })).toHaveTextContent("El de marzo");
    expect(screen.queryByText("El de la respuesta")).toBeNull();
    expect(pedido(PREGUNTAR)).toEqual([
      { ficha: { ...FICHA, vence_desde: "2027-03-01", vence_hasta: "2027-03-31" }, limite: 20 },
    ]);
    expect(p.corregir).not.toHaveBeenCalled();

    fireEvent.click(meses.getByRole("button", { name: /mar/i }));
    expect(screen.getByText("El de la respuesta")).toBeInTheDocument();
  });

  it.each([true, false])("el límite se mueve por meses enteros (a lo ancho: %s)", async (ancha) => {
    pantalla.ancha = ancha;
    dibujo = { puntos: VENCEN, meses: MESES };
    const p = responder(FICHA, { total: 2 }, [contrato()]);
    const limite = await screen.findByRole("slider", { name: "Hasta qué mes" });
    expect(limite).toHaveAttribute("aria-valuetext", "Hasta marzo");
    // De diciembre a mayo hay cinco pasos.
    const soltar = arrastrar(limite, [354, 590]);
    expect(limite).toHaveAttribute("aria-valuetext", "Hasta mayo");
    expect(titular()).toMatch(/^3 contratos vencen\s*de aquí a mayo\.$/);
    expect(p.corregir).not.toHaveBeenCalled();
    soltar();
    expect(p.corregir).toHaveBeenCalledExactlyOnceWith({ ...FICHA, vence_hasta: "2027-05-31" });
  });

  it("el límite no baja del mes desde el que se pide", async () => {
    dibujo = { puntos: VENCEN, meses: MESES };
    const desdeMarzo = { ...FICHA, vence_desde: "2027-03-10", vence_hasta: "2027-06-30" };
    const p = responder(desdeMarzo, { total: 2 }, [contrato()]);
    fireEvent.keyDown(await screen.findByRole("slider", { name: "Hasta qué mes" }), { key: "Home" });
    await waitFor(() => expect(p.corregir).toHaveBeenCalledWith({ ...desdeMarzo, vence_hasta: "2027-03-31" }));
  });

  it("unas fechas dentro de un solo mes también se pueden alargar", async () => {
    dibujo = { puntos: VENCEN, meses: MESES };
    const enMarzo = { ...FICHA, vence_desde: "2027-03-01", vence_hasta: "2027-03-20" };
    const p = responder(enMarzo, { total: 1 }, [contrato()]);
    const limite = await screen.findByRole("slider", { name: "Hasta qué mes" });
    expect(limite).toHaveAttribute("aria-valuetext", "Hasta el 20 de marzo");
    fireEvent.keyDown(limite, { key: "Home" });
    await waitFor(() => expect(p.corregir).toHaveBeenLastCalledWith({ ...enMarzo, vence_hasta: "2027-03-31" }));
    fireEvent.keyDown(limite, { key: "End" });
    await waitFor(() => expect(p.corregir).toHaveBeenLastCalledWith({ ...enMarzo, vence_hasta: "2027-05-31" }));
  });

  it.each([
    ["Home", "2027-02-28"],
    ["End", "2028-02-29"],
  ])("en un mes que no tiene 30 días, el límite llega a los extremos sin perderse (%s)", async (key, hasta) => {
    vi.setSystemTime(new Date("2027-02-10T10:00:00"));
    dibujo = { puntos: VENCEN, meses: [...MESES!, { mes: "2028-06", contratos: 1, importe: 1 }] };
    const desdeHoy = { ...FICHA, vence_desde: "2027-02-10" };
    const p = responder(desdeHoy, { total: 1 }, [contrato()]);
    fireEvent.keyDown(await screen.findByRole("slider", { name: "Hasta qué mes" }), { key });
    await waitFor(() => expect(p.corregir).toHaveBeenCalledWith({ ...desdeHoy, vence_hasta: hasta }));
  });

  it("en estrecho, los meses que ya pasaron se ven si se preguntó hasta uno de ellos", async () => {
    pantalla.ancha = false;
    dibujo = { puntos: [], meses: [{ mes: "2026-05", contratos: 3, importe: 1 }, ...MESES!] };
    responder({ vence_hasta: "2026-06-30" }, { total: 3 }, [contrato()]);
    const meses = within(await screen.findByRole("group", { name: "Contratos por mes" }));
    expect(meses.getByRole("button", { name: /^may.*vencieron/i })).toBeInTheDocument();
  });

  it("lo que no cubre la lista de un mes también se dice", async () => {
    dibujo = { puntos: VENCEN, meses: MESES };
    responder(FICHA, { total: 2 }, [contrato()]);
    const meses = within(await screen.findByRole("group", { name: "Contratos por mes" }));
    fetchWithAuth.mockResolvedValue(
      respuesta({ total: 1, contratos: [contrato()], avisos: [{ tipo: "posibles_repetidos", n: 5, de: 0 }] }),
    );
    fireEvent.click(meses.getByRole("button", { name: /mar/i }));
    expect(await screen.findByText("No se enseñan 5 contratos que pueden estar repetidos.")).toBeInTheDocument();
  });
});

describe("el ranking, en columnas", () => {
  const RANKING = [
    { clave: "1", nombre: "ACME SL", contratos: 9, importe: 250_000 },
    { clave: "2", nombre: "GLOBEX SA", contratos: 4, importe: 900_000 },
  ];
  const RESUMEN = { nombres: 31, con_nombre: 60, participaciones: 62, contratos: 70, primero_por_la_otra: RANKING[1] };

  it("pulsar una columna abre sus contratos, y los que no tienen columna van juntos", async () => {
    const p = responder({ salida: "ranking_empresas" }, { ranking: RANKING, resumen_ranking: RESUMEN });
    expect(screen.getByText("Otras 29 empresas")).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "ACME SL" })).toBeInTheDocument();
    pulsar(/^GLOBEX SA: 4 contratos/);
    expect(boton(/^GLOBEX SA: 4 contratos/)).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByRole("region", { name: "GLOBEX SA" })).toBeInTheDocument();
    expect(pedido(PREGUNTAR).at(-1)).toEqual({ ficha: { empresas: ["GLOBEX SA"], orden: "importe" }, limite: 20 });
    expect(p.corregir).not.toHaveBeenCalled();
  });

  it("los dudosos de la elegida van aparte, y una página que no llega se puede volver a pedir", async () => {
    const paginas = [
      respuesta({
        total: 30,
        total_dudosos: 1,
        contratos: [contrato()],
        dudosos: [contrato({ id_externo: "D", titulo: "El dudoso", dudas: ["tecnologia_posible"] })],
        ficha: fichaLeida(),
      }),
      new Error("x"),
      respuesta({ total: 30, contratos: [contrato({ id_externo: "Z", titulo: "El de la segunda" })] }),
    ];
    fetchWithAuth.mockImplementation((ruta: string) => {
      if (ruta !== PREGUNTAR) return Promise.resolve({ cada: 1, total_puntos: 0 });
      const pagina = paginas.shift()!;
      return pagina instanceof Error ? Promise.reject(pagina) : Promise.resolve(pagina);
    });
    responder({ salida: "ranking_empresas" }, { ranking: RANKING, resumen_ranking: RESUMEN });
    expect(await screen.findByRole("region", { name: "1 dudoso" })).toHaveTextContent("El dudoso");
    pulsar("Mostrar más");
    expect(await screen.findByText("No se pudieron cargar más contratos.")).toBeInTheDocument();
    pulsar("Reintentar");
    expect(await screen.findByText("El de la segunda")).toBeInTheDocument();
    expect(screen.queryByText("No se pudieron cargar más contratos.")).toBeNull();
  });

  it("si la elegida no tiene ninguno que enseñar, lo dice", async () => {
    suyos = [];
    responder({ salida: "ranking_empresas" }, { ranking: RANKING, resumen_ranking: RESUMEN });
    expect(await screen.findByText("ACME SL: no hay contratos que enseñar")).toBeInTheDocument();
    expect(boton("Ver los contratos")).toBeInTheDocument();
  });

  it("por importe no se dice cuánto suman las demás: no se sabe", () => {
    responder({ salida: "ranking_empresas", medida: "importe" }, { ranking: RANKING, resumen_ranking: RESUMEN });
    expect(boton(/^ACME SL: 9 contratos/)).toBeInTheDocument();
    expect(screen.queryByText("Otras 29 empresas")).toBeNull();
  });
});

describe("una suma por años, en vasos", () => {
  const FICHA: Ficha = { salida: "suma_adjudicado", por_anio: true };
  const CIFRAS: Respuesta["cifras"] = [
    { anio: 2025, valor: 1_000_000, contratos: 2 },
    { anio: 2026, valor: 2_000_000, contratos: 4 },
  ];
  const SUMANDOS = [
    punto({ id_externo: "G", titulo: "El grande", organo: "Ministerio de Defensa", importe: 1_400_000, anio: 2026 }),
    punto({ id_externo: "X", titulo: "El de 2025", importe: 600_000, anio: 2025 }),
    punto({ id_externo: "Y", importe: 400_000, anio: 2025 }),
    ...[300_000, 200_000, 100_000].map((importe, i) => punto({ id_externo: `P${i}`, importe, anio: 2026 })),
  ];

  it.each([true, false])("apartar el que más pesa vuelve a hacer la cuenta (a lo ancho: %s)", async (ancha) => {
    pantalla.ancha = ancha;
    dibujo = { puntos: SUMANDOS };
    const p = responder(FICHA, { cifras: CIFRAS });
    expect(titular()).toMatch(/^2 M ?€ en 2026\.\s*1 M ?€ en 2025\.$/);
    expect(
      await screen.findByText(/^Un solo contrato, el del Ministerio de Defensa, suma 1,4 M ?€: más de la mitad/),
    ).toBeVisible();

    pulsar("Apartar el del Ministerio de Defensa");
    expect(titular()).toMatch(/^600 mil ?€ en 2026\./);
    expect(
      screen.getByText(/^Sin el del Ministerio de Defensa, 2026 queda un 40% por debajo de 2025\.$/),
    ).toBeInTheDocument();
    // La tabla es la misma cuenta.
    expect(within(screen.getByRole("table")).getAllByRole("row")[1]).toHaveTextContent(/2026.*600/);

    pulsar(/^Volver a contar el del Ministerio de Defensa/);
    expect(titular()).toMatch(/^2 M/);
    expect(p.corregir).not.toHaveBeenCalled();
  });

  it("de un año se ven sus sumandos, y cualquiera se aparta desde la lista", async () => {
    dibujo = { puntos: SUMANDOS };
    responder(FICHA, { cifras: CIFRAS });
    const lista = await screen.findByRole("region", { name: "Los 4 contratos de 2026" });
    expect(within(lista).getAllByRole("listitem")).toHaveLength(4);
    fireEvent.click(within(screen.getByRole("group", { name: "Año" })).getByRole("button", { name: "2025" }));
    const del2025 = screen.getByRole("region", { name: "Los 2 contratos de 2025" });
    fireEvent.click(within(del2025).getByRole("button", { name: "Apartar: El de 2025" }));
    expect(within(del2025).getByRole("button", { name: "Volver a contar: El de 2025" })).toBeInTheDocument();
    expect(titular()).toMatch(/400 mil ?€ en 2025\.$/);
  });

  it("apartar el único de un año no cambia de año", async () => {
    dibujo = { puntos: [...SUMANDOS, punto({ id_externo: "U", titulo: "El único", importe: 50_000, anio: 2027 })] };
    responder(FICHA, { cifras: [...CIFRAS!, { anio: 2027, valor: 50_000, contratos: 1 }] });
    const lista = await screen.findByRole("region", { name: "El contrato de 2027" });
    fireEvent.click(within(lista).getByRole("button", { name: "Apartar: El único" }));
    expect(within(lista).getByRole("button", { name: "Volver a contar: El único" })).toBeInTheDocument();
    expect(screen.getByText("Sin el de INTA.")).toBeInTheDocument();
  });

  it("apartar todos los de un año lo deja en cero, aunque sus importes lleven céntimos", async () => {
    const importes = [1_200_000.1, 800_000.2, 350_000.3];
    const de2027 = importes.map((importe, i) =>
      punto({ id_externo: `U${i}`, titulo: `Único ${i}`, importe, anio: 2027 }),
    );
    dibujo = { puntos: [...SUMANDOS, ...de2027] };
    const valor = importes.reduce((a, b) => a + b);
    responder(FICHA, { cifras: [...CIFRAS!, { anio: 2027, valor, contratos: 3 }] });
    const lista = await screen.findByRole("region", { name: "Los 3 contratos de 2027" });
    for (const i of [0, 1, 2]) fireEvent.click(within(lista).getByRole("button", { name: `Apartar: Único ${i}` }));
    expect(titular()).toMatch(/^0 ?€ en 2027\./);
    expect(screen.getByText("Sin los que has apartado.")).toBeInTheDocument();
  });

  it("apartar se anuncia, y el foco se queda donde se puede deshacer", async () => {
    dibujo = { puntos: SUMANDOS };
    responder(FICHA, { cifras: CIFRAS });
    const apartar = await screen.findByRole("button", { name: "Apartar el del Ministerio de Defensa" });
    expect(screen.getByRole("heading", { level: 2 }).closest('[aria-live="polite"]')).not.toBeNull();
    apartar.focus();
    fireEvent.click(apartar);
    const volver = boton(/^Volver a contar el del Ministerio de Defensa/);
    expect(volver).toHaveFocus();
    fireEvent.click(volver);
    expect(boton("Apartar el del Ministerio de Defensa")).toHaveFocus();
  });

  it("si el botón pulsado desaparece, el foco no se pierde", async () => {
    dibujo = { puntos: SUMANDOS };
    responder(FICHA, { cifras: CIFRAS });
    const lista = await screen.findByRole("region", { name: "Los 4 contratos de 2026" });
    fireEvent.click(
      within(lista)
        .getAllByRole("button", { name: /^Apartar/ })
        .at(-1)!,
    );
    const volver = boton(/^Volver a contar el de INTA/);
    volver.focus();
    fireEvent.click(volver);
    expect(screen.getByRole("group", { name: "Apartar de la suma" })).toHaveFocus();
  });

  it("si de un año no llegan todos, solo lo compara cuando lo que falta no cambia la frase", async () => {
    dibujo = { puntos: SUMANDOS };
    const cifras = (valor: number) => [{ anio: 2025, valor, contratos: 90 }, CIFRAS[1]];
    // Lo que puso allí el apartado es, como mucho, lo del menor que se ve: 400.000.
    const { rerender } = responder(FICHA, { cifras: cifras(1_500_000) });
    fireEvent.click(await screen.findByRole("button", { name: /^Apartar el del/ }));
    expect(
      screen.getByText("Sin el del Ministerio de Defensa. En 2025 solo se quita lo que se dibuja."),
    ).toBeInTheDocument();
    rerender(FICHA, { cifras: cifras(900_000_000) });
    expect(screen.getByText(/2026 queda un 100% por debajo de 2025/)).toBeInTheDocument();
  });

  it("si no han llegado todos, dice cuántos enseña, y lo que pesa el mayor es sobre la suma entera", async () => {
    dibujo = { puntos: SUMANDOS };
    responder(FICHA, { cifras: [{ anio: 2026, valor: 9_000_000, contratos: 900 }] });
    expect(await screen.findByRole("heading", { name: "Los 4 mayores de 900 contratos de 2026" })).toBeInTheDocument();
    expect(screen.getByText("Se dibujan los 4 mayores")).toBeInTheDocument();
    expect(screen.queryByText(/^Un solo contrato/)).toBeNull();
    expect(screen.queryByRole("button", { name: /^Apartar el/ })).toBeNull();
  });

  it("un contrato que pone algo en dos años se aparta de los dos, y se vuelve a contar una vez", async () => {
    const repetido = [
      ...SUMANDOS,
      punto({ id_externo: "G", organo: "Ministerio de Defensa", importe: 100_000, anio: 2025 }),
    ];
    dibujo = { puntos: repetido };
    responder(FICHA, { cifras: [{ anio: 2025, valor: 1_100_000, contratos: 3 }, CIFRAS[1]] });
    fireEvent.click(await screen.findByRole("button", { name: "Apartar el del Ministerio de Defensa" }));
    expect(titular()).toMatch(/^600 mil ?€ en 2026\.\s*1 M ?€ en 2025\.$/);
    expect(screen.getAllByRole("button", { name: /^Volver a contar el/ })).toHaveLength(1);
    expect(boton(/^Volver a contar el del Ministerio de Defensa, 1,5\sM/)).toBeInTheDocument();
  });
});

it("un recuento por años se pulsa por su columna y enseña los de ese año", async () => {
  const p = responder(
    { salida: "recuento", por_anio: true, tecnologias: ["SAP"] },
    {
      cifras: [
        { anio: 2025, valor: 10, contratos: 10 },
        { anio: 2026, valor: 12, contratos: 12 },
      ],
    },
  );
  expect(titular()).toMatch(/^12 contratos en 2026\.\s*10 contratos en 2025\.$/);
  expect(await screen.findByRole("region", { name: "Contratos de 2026" })).toBeInTheDocument();
  pulsar("2025: 10 contratos");
  expect(await screen.findByRole("region", { name: "Contratos de 2025" })).toBeInTheDocument();
  expect(pedido(PREGUNTAR).at(-1)).toEqual({
    ficha: { tecnologias: ["SAP"], publicada_desde: "2025-01-01", publicada_hasta: "2025-12-31" },
    limite: 20,
  });
  expect(p.corregir).not.toHaveBeenCalled();
});

describe("el mural de los pliegos", () => {
  const pasaje = { documento_id: 7, tipo: "technical", filename: "PPT.pdf", page_number: 3, tramos: [] };
  const ver = (error: Error | null = null) =>
    render(
      <InvestigadorResults
        error={error}
        results={[resultado({ pasaje }), resultado({ id_externo: "B", organo_contratacion: "Metro de Madrid" })]}
        pliegos={[
          paginasPliego({ con_todo: [3], con_parte: [9] }),
          paginasPliego({ licitacion_id: "B", documento_id: 9, paginas: 50, con_todo: [1, 2] }),
        ]}
        total={2}
        interpretacion={null}
        source="fts"
        orden="relevancia"
        onOrdenar={vi.fn()}
        alerta={{ href: "/mi-watchlist", sinGuardar: [] }}
        hayFiltrosEntendidos={false}
        hayAmbito={false}
        onBuscarTalCual={vi.fn()}
        onBuscarSinAmbito={vi.fn()}
        seleccion={[]}
        seleccionLlena={false}
        onAlternar={vi.fn()}
      />,
      { wrapper: conProveedores() },
    );

  it("dice en cuántas páginas está, y pulsar un pliego lleva a su tarjeta", () => {
    ver();
    const mural = within(screen.getByRole("group", { name: "Páginas de los pliegos" }));
    expect(mural.getByRole("button", { name: /Sevilla: 1 de 30 páginas/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("La que se cita abajo")).toBeInTheDocument();
    const madrid = mural.getByRole("button", { name: /Metro de Madrid: 2 de 50 páginas/ });
    fireEvent.click(madrid);
    expect(madrid).toHaveAttribute("aria-pressed", "true");
    expect(document.activeElement).toHaveAttribute("data-expediente", "B");
  });

  it("si repetir la búsqueda falla, lo dice encima de la lista que había", () => {
    ver(new Error("x"));
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudo completar la búsqueda");
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });

  it("en estrecho no hay mural: cada tarjeta lleva sus páginas", () => {
    pantalla.ancha = false;
    ver();
    expect(screen.queryByRole("group", { name: "Páginas de los pliegos" })).toBeNull();
    expect(screen.getAllByRole("article")).toHaveLength(2);
  });
});

describe("las tecnologías, antes de preguntar", () => {
  const TECNOLOGIAS = {
    tecnologias: [
      { tecnologia: "SAP", count: 1200 },
      { tecnologia: "Ciberseguridad", count: 400 },
      { tecnologia: "Microsoft Dynamics / Azure", count: 90 },
      { tecnologia: "Nada", count: 0 },
    ],
  };
  const ver = (props: Partial<Parameters<typeof DunasTecnologia>[0]> = {}) => {
    const onTexto = vi.fn();
    render(<DunasTecnologia texto="" onTexto={onTexto} preguntas conAmbito={false} {...props} />, {
      wrapper: conProveedores(),
    });
    return onTexto;
  };
  beforeEach(() => void apiGet.mockResolvedValue(TECNOLOGIAS));

  it.each([true, false])("pulsar una empieza la frase, sin buscar todavía (a lo ancho: %s)", async (ancha) => {
    pantalla.ancha = ancha;
    const onTexto = ver();
    fireEvent.click(await screen.findByRole("button", { name: /Ciberseguridad/ }));
    expect(onTexto).toHaveBeenCalledWith("contratos de ciberseguridad");
    pulsar(/Microsoft Dynamics/);
    expect(onTexto).toHaveBeenCalledWith("contratos de Microsoft Dynamics");
    // Una tecnología sin licitaciones no tiene nada que dibujar.
    expect(screen.getAllByRole("button")).toHaveLength(3);
  });

  it("con una elegida ofrece cómo seguir la frase", async () => {
    const onTexto = ver({ texto: "contratos de SAP" });
    const sigue = within(await screen.findByRole("group", { name: "Sigue con" }));
    expect(screen.getByRole("button", { name: /^SAP/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(sigue.getByRole("button", { name: "en sanidad" }));
    expect(onTexto).toHaveBeenCalledWith("contratos de SAP en sanidad");
  });

  it("sin las preguntas, la caja busca palabras: solo el nombre", async () => {
    const onTexto = ver({ preguntas: false });
    fireEvent.click(await screen.findByRole("button", { name: /SAP/ }));
    expect(onTexto).toHaveBeenCalledWith("SAP");
  });

  it("si la búsqueda irá por el ámbito, avisa de que estos recuentos no lo llevan", async () => {
    ver({ preguntas: false, conAmbito: true });
    expect(await screen.findByText(/también fuera de tu ámbito/)).toBeInTheDocument();
  });

  it("si no llegan, no queda ni un aviso ni un hueco con botones", async () => {
    apiGet.mockRejectedValue(new Error("x"));
    ver();
    await waitFor(() => expect(apiGet).toHaveBeenCalled());
    expect(screen.queryAllByRole("button")).toEqual([]);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
