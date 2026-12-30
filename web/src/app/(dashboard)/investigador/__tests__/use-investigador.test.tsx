/**
 * `useInvestigador`: qué se pide, cuándo y con qué. La URL (nuqs), la caché de
 * consultas y el almacén del asistente son los de verdad; se doblan la red y el ámbito.
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { SearchResult, SemanticSearchResponse } from "../_lib/types";
import { conProveedores } from "@/test/proveedores";
import { interpretacion, resultado } from "./datos";

const fetchWithAuth = vi.hoisted(() => vi.fn());
// Las consultas recientes de la cuenta: un servidor en memoria.
const cuenta = vi.hoisted(() => ({ consultas: [] as string[] }));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
  apiGet: async () => ({ consultas: [...cuenta.consultas] }),
  apiMutate: async (_metodo: string, _ruta: string, { consulta }: { consulta: string }) => {
    cuenta.consultas = [consulta, ...cuenta.consultas.filter((c) => c !== consulta)].slice(0, 10);
    return { consultas: [...cuenta.consultas] };
  },
}));

const registrarEvento = vi.hoisted(() => vi.fn());
vi.mock("@/lib/analytics", () => ({ registrarEvento }));

const ambito = vi.hoisted(() => ({
  ccaas: [] as string[],
  tecnologias: [] as string[],
  rango: { desde: null as string | null, hasta: null as string | null },
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => ambito }));
vi.mock("@/hooks/use-ask", () => ({ useAskModels: () => ({ data: ["modelo-a"] }) }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: 1, email: "ana@example.com" } }) }));

import { MAX_EXPEDIENTES_ASISTENTE, useInvestigador } from "../_hooks/use-investigador";
import { useAsistente } from "@/lib/asistente-store";

const asistente = () => useAsistente.getState();
const hit = (id: string, extra: Partial<SearchResult> = {}) =>
  resultado({ id_externo: id, titulo: `Título ${id}`, ...extra });

function respuesta(extra: Partial<SemanticSearchResponse> = {}): SemanticSearchResponse {
  return {
    q: "sap",
    top_k: 10,
    source: "fts",
    hits: [hit("A"), hit("B")],
    hay_mas: false,
    elapsed_ms: 12,
    interpretacion: interpretacion({ texto: "sap", terminos: ["sap"] }),
    ...extra,
  };
}

/** Deja la siguiente búsqueda en el aire; lo que devuelve la contesta. */
function respuestaPendiente() {
  let responder: (r: SemanticSearchResponse) => void = () => {};
  fetchWithAuth.mockReturnValueOnce(new Promise((r) => (responder = r)));
  return (extra?: Partial<SemanticSearchResponse>) => act(() => responder(respuesta(extra)));
}

/** El cuerpo de la última petición de búsqueda. */
function cuerpo(): Record<string, unknown> {
  const llamada = fetchWithAuth.mock.calls.at(-1);
  expect(llamada?.[0]).toBe("/api/v1/search/semantic");
  return JSON.parse((llamada?.[1] as { body: string }).body) as Record<string, unknown>;
}

const pedidas = (veces: number) => waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(veces));

function montar(searchParams = "") {
  const urls: UrlUpdateEvent[] = [];
  const Proveedores = conProveedores();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <Proveedores>
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={(e) => urls.push(e)} hasMemory>
        {children}
      </NuqsTestingAdapter>
    </Proveedores>
  );
  const { result } = renderHook(() => useInvestigador(), { wrapper });
  return { result, enUrl: (parametro: string) => urls.at(-1)?.searchParams.get(parametro), urls };
}

/** Montado con `?consulta=sap` y su lista ya en pantalla. */
async function montarConLista() {
  const montado = montar("?consulta=sap");
  await waitFor(() => expect(montado.result.current.searchResults).toHaveLength(2));
  return montado;
}

beforeEach(() => {
  window.localStorage.clear();
  cuenta.consultas = [];
  fetchWithAuth.mockReset().mockImplementation(async () => respuesta());
  registrarEvento.mockReset();
  asistente().reiniciar();
  ambito.ccaas = [];
  ambito.tecnologias = [];
  ambito.rango = { desde: null, hasta: null };
});

describe("la consulta vive en la URL", () => {
  it("en blanco no pide nada y enseña el vacío", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.models).toEqual(["modelo-a"]));

    expect(result.current.showEmpty).toBe(true);
    expect(result.current.searchResults).toBeNull();
    expect(fetchWithAuth).not.toHaveBeenCalled();
  });

  it("buscar unas palabras la escribe en la URL, como entrada del historial, y no abre el asistente", async () => {
    const { result, urls, enUrl } = montar();

    act(() => result.current.setTexto("  licencias sap  "));
    act(() => result.current.submit());

    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    expect(enUrl("consulta")).toBe("licencias sap");
    expect(urls.at(-1)?.options.history).toBe("push");
    expect(result.current.consulta).toBe("licencias sap");
    expect(result.current.texto).toBe("licencias sap");
    expect(result.current.showEmpty).toBe(false);
    expect(fetchWithAuth).toHaveBeenCalledTimes(1);
    expect(cuerpo()).toEqual({ q: "licencias sap", top_k: 10, alpha: 0.7, interpretar: true });
    expect(fetchWithAuth.mock.calls[0][1].method).toBe("POST");
    expect(asistente()).toMatchObject({ pedido: null, abierto: false });
  });

  it("con la consulta ya en la URL busca al montar, y rellena la caja", async () => {
    const { result } = montar("?consulta=baja+temeraria");

    expect(result.current.texto).toBe("baja temeraria");
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(cuerpo().q).toBe("baja temeraria");
    // Recargar o volver no despierta al asistente: no hay gesto que lo pida.
    expect(asistente()).toMatchObject({ pedido: null, abierto: false });
  });

  it("repetir la consulta la vuelve a pedir y lo dice, sin soltar la lista ni lo marcado", async () => {
    const { result } = await montarConLista();
    act(() => result.current.alternarSeleccion(hit("A")));
    const responder = respuestaPendiente();

    act(() => result.current.submit("sap"));

    await waitFor(() => expect(result.current.buscando).toBe(true));
    // La lista sigue: no es un esqueleto, es «Buscando…» en el botón.
    expect(result.current.loading).toBe(false);
    responder();
    await waitFor(() => expect(result.current.buscando).toBe(false));
    expect(fetchWithAuth).toHaveBeenCalledTimes(2);
    expect(result.current.seleccion.map((s) => s.id)).toEqual(["A"]);
  });

  it("el evento de búsqueda se emite al pedir, sin el término", async () => {
    fetchWithAuth.mockResolvedValue(respuesta({ hits: [] }));
    const { result } = montar();

    act(() => result.current.submit("algo que no existe"));

    await waitFor(() =>
      expect(registrarEvento.mock.calls).toEqual([
        ["busqueda_realizada", { superficie: "investigador", con_resultados: "no" }],
      ]),
    );
  });

  it("un fallo se enseña, no entra en «Recientes» y se puede reintentar", async () => {
    fetchWithAuth.mockRejectedValueOnce(new Error("503"));
    const { result } = montar();

    act(() => result.current.submit("sap"));
    await waitFor(() => expect(result.current.error).toBeInstanceOf(Error));
    expect(result.current.searchResults).toBeNull();
    expect(result.current.history).toEqual([]);

    act(() => result.current.reintentar());
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    expect(result.current.error).toBeNull();
  });
});

describe("historial y ajustes", () => {
  it("cada consulta entra en «Recientes», sin repetirse, y la cuenta la conserva al recargar", async () => {
    const { result } = montar();

    act(() => result.current.submit("uno"));
    await waitFor(() => expect(result.current.history).toEqual(["uno"]));
    act(() => result.current.submit("dos"));
    await waitFor(() => expect(result.current.history).toEqual(["dos", "uno"]));
    // Volver a una que ya está en la caché también la sube arriba.
    act(() => result.current.submit("uno"));

    await waitFor(() => expect(result.current.history).toEqual(["uno", "dos"]));
    cleanup();
    const otra = montar();
    await waitFor(() => expect(otra.result.current.history).toEqual(["uno", "dos"]));
  });

  it("«Resultados» cambia la petición", async () => {
    const { result } = await montarConLista();
    act(() => result.current.updateConfig({ topK: 25 }));
    await pedidas(2);
    expect(cuerpo().top_k).toBe(25);
  });

  it("con ajustes guardados, una recarga pide una sola vez y con ellos", async () => {
    window.localStorage.setItem("lsap:v1:investigador_config", JSON.stringify({ topK: 30 }));
    montar("?consulta=sap");

    await pedidas(1);
    expect(cuerpo().top_k).toBe(30);
    await new Promise((r) => setTimeout(r, 20));
    expect(fetchWithAuth).toHaveBeenCalledTimes(1);
  });
});

it("el ámbito se aplica de serie; sin aplicarlo no viaja, pero se sigue sabiendo que está puesto", async () => {
  ambito.ccaas = ["Madrid", "Cataluña"];
  ambito.tecnologias = ["SAP"];
  ambito.rango = { desde: "2026-01-01", hasta: null };
  const { result } = montar("?consulta=sap");

  await pedidas(1);
  expect(cuerpo()).toMatchObject({ ccaa: ["Madrid", "Cataluña"], tecnologia: ["SAP"], fecha_desde: "2026-01-01" });
  expect(cuerpo()).not.toHaveProperty("fecha_hasta");
  expect(result.current.ambito).toEqual(["Madrid", "Cataluña", "SAP", "1 ene 2026 → …"]);
  expect(result.current.filtros.ccaa).toEqual(["Madrid", "Cataluña"]);

  act(() => result.current.updateConfig({ aplicarAmbito: false }));

  await pedidas(2);
  expect(cuerpo()).not.toHaveProperty("ccaa");
  expect(cuerpo()).not.toHaveProperty("fecha_desde");
  expect(result.current.filtros).toEqual({});
  expect(result.current.ambito).toContain("Madrid");
});

describe("lo entendido de la frase", () => {
  it("llega de la respuesta, también el orden si nadie elige otro", async () => {
    const leida = interpretacion({ ccaa: ["Andalucía"], orden: "recientes" });
    fetchWithAuth.mockResolvedValue(respuesta({ interpretacion: leida }));
    const { result } = montar("?consulta=últimas+de+sap+en+Andalucía");

    await waitFor(() => expect(result.current.interpretacion?.ccaa).toEqual(["Andalucía"]));
    expect(result.current.talCual).toBe(false);
    expect(result.current.orden).toBe("recientes");
    expect(cuerpo()).not.toHaveProperty("orden");
  });

  it("«tal cual» vuelve a buscar sin interpretar, y queda en la URL", async () => {
    const { result, enUrl } = montar("?consulta=sap+en+Andalucía");
    await pedidas(1);

    act(() => result.current.buscarTalCual());

    await pedidas(2);
    expect(cuerpo().interpretar).toBe(false);
    expect(enUrl("tal_cual")).toBe("1");
    expect(result.current.talCual).toBe(true);

    act(() => result.current.leerFrase());
    await waitFor(() => expect(result.current.talCual).toBe(false));
    expect(enUrl("tal_cual")).toBeNull();
  });

  it("cada filtro se quita por separado, se acumula en la URL y se recupera", async () => {
    const { result, enUrl } = montar("?consulta=sap+en+Andalucía+en+plazo");
    await pedidas(1);
    expect(cuerpo()).not.toHaveProperty("omitir");

    act(() => result.current.quitarFiltro("lugar"));
    await waitFor(() => expect(cuerpo().omitir).toEqual(["lugar"]));
    act(() => result.current.quitarFiltro("en_plazo"));
    await waitFor(() => expect(cuerpo().omitir).toEqual(["lugar", "en_plazo"]));

    expect(cuerpo().interpretar).toBe(true);
    expect(enUrl("sin")).toBe("lugar,en_plazo");
    expect(result.current.hayQuitados).toBe(true);

    act(() => result.current.leerFrase());
    await waitFor(() => expect(result.current.hayQuitados).toBe(false));
  });

  it("un filtro inventado en la URL no llega a la API", async () => {
    montar("?consulta=sap&sin=lugar,loquesea&orden=azar");
    await pedidas(1);
    expect(cuerpo().omitir).toEqual(["lugar"]);
    expect(cuerpo()).not.toHaveProperty("orden");
  });

  it("una consulta nueva vuelve a leer la frase", async () => {
    const { result, enUrl } = montar("?consulta=sap&tal_cual=1&sin=lugar&orden=plazo");
    await pedidas(1);
    expect(cuerpo().interpretar).toBe(false);

    act(() => result.current.submit("oracle en Madrid"));

    await pedidas(2);
    expect(cuerpo().interpretar).toBe(true);
    expect(cuerpo()).not.toHaveProperty("omitir");
    expect(cuerpo()).not.toHaveProperty("orden");
    for (const parametro of ["tal_cual", "sin", "orden"]) expect(enUrl(parametro)).toBeNull();
  });
});

describe("lo que dice la respuesta", () => {
  it("reordenar pide la búsqueda entera, con la lista a la vista y sin contar como otra", async () => {
    fetchWithAuth.mockResolvedValue(respuesta({ total: 522 }));
    const { result, enUrl } = await montarConLista();
    expect(result.current.total).toBe(522);
    expect(result.current.orden).toBe("relevancia");

    act(() => result.current.ordenar("plazo"));

    await waitFor(() => expect(cuerpo().orden).toBe("plazo"));
    expect(result.current.searchResults).toHaveLength(2);
    expect(result.current.orden).toBe("plazo");
    expect(enUrl("orden")).toBe("plazo");
    expect(registrarEvento).toHaveBeenCalledTimes(1);
  });

  it("si la API no contó no hay total, y por texto no se ofrece «Tipo de coincidencia»", async () => {
    const { result } = await montarConLista();
    expect(result.current.total).toBeNull();
    expect(result.current.searchSource).toBe("fts");
    expect(result.current.fusionDisponible).toBe(false);
  });

  it("«Tipo de coincidencia» aparece con la primera respuesta que combina, y se queda", async () => {
    fetchWithAuth.mockResolvedValueOnce(respuesta({ source: "rrf" }));
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.fusionDisponible).toBe(true));

    act(() => result.current.submit("oracle"));

    await waitFor(() => expect(result.current.searchSource).toBe("fts"));
    expect(result.current.fusionDisponible).toBe(true);
  });
});

describe("el asistente", () => {
  it("una pregunta se busca y además abre el asistente, en una conversación nueva", async () => {
    const { result } = montar();

    act(() => result.current.submit("¿Qué es un PCAP?"));

    await pedidas(1);
    expect(asistente().abierto).toBe(true);
    expect(asistente().pedido).toMatchObject({ texto: "¿Qué es un PCAP?", nueva: true });
    expect(asistente().contexto).toEqual({ expedientes: [], origen: "investigador" });
    expect(asistente().opciones).toEqual({ model: undefined, topK: 10, extras: {} });
  });

  it("«Resultados» no se manda al asistente por encima de lo que admite", () => {
    const { result } = montar();
    act(() => result.current.updateConfig({ topK: 50, model: "modelo-a" }));

    act(() => result.current.preguntar("¿y el plazo?"));

    expect(asistente().opciones).toMatchObject({ topK: 20, model: "modelo-a" });
    // Una pregunta de seguimiento continúa la conversación.
    expect(asistente().pedido).toMatchObject({ texto: "¿y el plazo?", nueva: false });
  });

  it.each([
    ["el ámbito y «tal cual»", "&tal_cual=1", ["Madrid"], { ccaa: ["Madrid"], interpretar: false }],
    ["los filtros quitados", "&sin=lugar", [], { omitir: ["lugar"] }],
  ])("%s viajan también al asistente", (_caso, search, ccaas, extras) => {
    ambito.ccaas = ccaas;
    const { result } = montar(`?consulta=sap+en+Madrid${search}`);
    act(() => result.current.preguntar("¿cuál es la mayor?"));
    expect(asistente().opciones).toMatchObject({ extras });
  });

  it("una pregunta nueva desde la caja no hereda el «tal cual» de la consulta anterior", async () => {
    const { result } = montar("?consulta=sap+en+Madrid&tal_cual=1");
    await pedidas(1);

    act(() => result.current.submit("¿Qué hay abierto en Galicia?"));

    await pedidas(2);
    expect(cuerpo().interpretar).toBe(true);
    expect(asistente().opciones).toMatchObject({ extras: {} });
    expect(asistente().contexto.expedientes).toEqual([]);
  });

  it("una pregunta vacía no se manda", () => {
    const { result } = montar();
    act(() => result.current.preguntar("   "));
    expect(asistente().pedido).toBeNull();
  });

  it("los resultados marcados son el alcance de la siguiente pregunta", async () => {
    const { result } = await montarConLista();

    act(() => result.current.alternarSeleccion(hit("A")));
    act(() => result.current.alternarSeleccion(hit("B", { titulo: null })));
    const expedientes = [
      { id: "A", titulo: "Título A" },
      { id: "B", titulo: "B" },
    ];
    expect(result.current.seleccion).toEqual(expedientes);
    // Marcar ya es el contexto del asistente, con los ajustes del Investigador.
    expect(asistente().contexto).toEqual({ expedientes, origen: "investigador" });
    expect(asistente().opciones).toMatchObject({ topK: 10 });

    // «Preguntar por lo marcado» abre sobre ellos, sin preguntar nada aún.
    act(() => result.current.abrirAsistente());
    expect(asistente()).toMatchObject({ abierto: true, pedido: null, contexto: { expedientes } });

    act(() => result.current.preguntar("compara los plazos", { nueva: true }));
    expect(asistente().pedido).toMatchObject({ texto: "compara los plazos", nueva: true });
    expect(asistente().contexto.expedientes).toEqual(expedientes);
  });

  it("marcar dos veces desmarca, y no caben más de tres", () => {
    const { result } = montar();

    act(() => result.current.alternarSeleccion(hit("A")));
    act(() => result.current.alternarSeleccion(hit("A")));
    expect(result.current.seleccion).toEqual([]);

    for (const id of ["A", "B", "C", "D"]) act(() => result.current.alternarSeleccion(hit(id)));
    expect(result.current.seleccion.map((s) => s.id)).toEqual(["A", "B", "C"]);
    expect(result.current.seleccion).toHaveLength(MAX_EXPEDIENTES_ASISTENTE);
    expect(result.current.seleccionLlena).toBe(true);

    act(() => result.current.quitarSeleccion("B"));
    expect(result.current.seleccion.map((s) => s.id)).toEqual(["A", "C"]);
    expect(result.current.seleccionLlena).toBe(false);
  });

  it("una consulta nueva suelta lo marcado: era de la lista anterior", async () => {
    const { result } = await montarConLista();
    act(() => result.current.alternarSeleccion(hit("A")));

    act(() => result.current.submit("oracle"));

    await waitFor(() => expect(result.current.seleccion).toEqual([]));
  });

  it("cambiar los ajustes con el asistente abierto los lleva a la siguiente pregunta", async () => {
    const { result } = await montarConLista();
    act(() => result.current.alternarSeleccion(hit("A")));
    expect(asistente().opciones).toMatchObject({ model: undefined });

    act(() => result.current.updateConfig({ model: "modelo-a" }));
    act(() => result.current.buscarTalCual());

    await waitFor(() =>
      expect(asistente().opciones).toMatchObject({ model: "modelo-a", extras: { interpretar: false } }),
    );
  });

  it("lo que puso otra pantalla ni cuenta como selección ni lo pisan los ajustes", async () => {
    asistente().abrir({
      contexto: { expedientes: [{ id: "Z", titulo: "Otra" }], origen: "ficha" },
      opciones: { model: "de-la-ficha" },
    });
    const { result } = montar();
    expect(result.current.seleccion).toEqual([]);

    act(() => result.current.updateConfig({ model: "modelo-a" }));

    await waitFor(() => expect(result.current.config.model).toBe("modelo-a"));
    expect(asistente().opciones).toMatchObject({ model: "de-la-ficha" });
  });

  it("sin consulta la pantalla está vacía aunque haya conversación: vive en el asistente", () => {
    asistente().abrir({ pregunta: "hola" });
    expect(montar().result.current.showEmpty).toBe(true);
  });
});

it("«Mostrar más» pide la tanda siguiente sin perder la lista; otra consulta vuelve a la primera", async () => {
  fetchWithAuth.mockResolvedValueOnce(respuesta({ hay_mas: true }));
  const { result } = await montarConLista();
  const responder = respuestaPendiente();

  act(() => result.current.mostrarMas?.());

  await pedidas(2);
  expect(cuerpo().top_k).toBe(20);
  expect(result.current.searchResults).toHaveLength(2);
  expect(result.current.cargandoMas).toBe(true);
  expect(result.current.loading).toBe(false);

  responder({ hits: [hit("A"), hit("B"), hit("C")] });
  await waitFor(() => expect(result.current.searchResults).toHaveLength(3));
  expect(result.current.mostrarMas).toBeNull();
  // No es otra búsqueda: el embudo la cuenta una vez.
  expect(registrarEvento).toHaveBeenCalledTimes(1);

  act(() => result.current.submit("oracle"));
  await waitFor(() => expect(cuerpo()).toMatchObject({ q: "oracle", top_k: 10 }));
});
