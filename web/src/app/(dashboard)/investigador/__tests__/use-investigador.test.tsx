/**
 * `useInvestigador` sin árbol de render: qué se pide, cuándo y con qué.
 *
 * La URL es la real (nuqs con su adaptador de pruebas) y la caché de React
 * Query también, y el almacén del asistente único también: es el contrato
 * entre el Investigador y el panel. Se doblan la red y el ámbito. Lo que se
 * fija aquí es lo que la pantalla no deja ver fácil:
 *
 * - la consulta vive en la URL y la petición entera entra en la clave de caché;
 * - una pregunta abre el asistente y unas palabras sueltas no;
 * - el alcance del asistente —los marcados o todas— viaja con cada pregunta;
 * - «Resultados» no se manda al asistente por encima de lo que admite.
 *
 * Hasta 2026-10 el Investigador tenía su propio chat al lado de la lista; hoy
 * abre el asistente de toda la consola con su contexto y sus ajustes.
 */

import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NuqsTestingAdapter, type UrlUpdateEvent } from "nuqs/adapters/testing";
import type { SearchResult, SemanticSearchResponse } from "../_lib/types";

const fetchWithAuth = vi.hoisted(() => vi.fn());
// Las consultas recientes de la cuenta: un servidor en memoria que se vacía en
// cada test (`beforeEach`).
const cuenta = vi.hoisted(() => ({ consultas: [] as string[] }));
vi.mock("@/lib/api-client", () => ({
  fetchWithAuth,
  apiGet: vi.fn(() => Promise.resolve({ consultas: [...cuenta.consultas] })),
  apiMutate: vi.fn((_metodo: string, _ruta: string, cuerpo: { consulta: string }) => {
    cuenta.consultas = [cuerpo.consulta, ...cuenta.consultas.filter((c) => c !== cuerpo.consulta)].slice(0, 10);
    return Promise.resolve({ consultas: [...cuenta.consultas] });
  }),
}));

const registrarEvento = vi.hoisted(() => vi.fn());
vi.mock("@/lib/analytics", () => ({ registrarEvento }));

const ambito = vi.hoisted(() => ({
  ccaas: [] as string[],
  tecnologias: [] as string[],
  rango: { desde: null as string | null, hasta: null as string | null },
}));
vi.mock("@/lib/filters", () => ({ useFilters: () => ambito }));

vi.mock("@/hooks/use-ask", () => ({
  useAskModels: () => ({ data: ["modelo-a"] }),
}));

vi.mock("@/lib/auth", () => ({
  useSession: () => ({
    user: { user_id: 1, email: "ana@example.com", is_admin: false, mfa_required: false },
    isLoading: false,
    isAuthenticated: true,
    isAdmin: false,
    error: null,
    refresh: vi.fn(),
  }),
}));

import { MAX_EXPEDIENTES_ASISTENTE, useInvestigador } from "../_hooks/use-investigador";
import { useAsistente } from "@/lib/asistente-store";

/** Lo último que el Investigador le pidió al asistente. */
function pedido() {
  return useAsistente.getState().pedido;
}

function hit(id: string, extra: Partial<SearchResult> = {}): SearchResult {
  return {
    id_externo: id,
    titulo: `Título ${id}`,
    organo_contratacion: "Órgano",
    importe: 1000,
    descripcion: null,
    url: null,
    fecha_publicacion: "2026-01-01",
    fecha_limite: null,
    ccaa: "Madrid",
    estado: "PUB",
    tecnologia: null,
    score: 1,
    coincide_en: ["anuncio"],
    terminos_ausentes: [],
    titulo_tramos: [],
    extracto: [],
    pasaje: null,
    ...extra,
  };
}

function respuesta(extra: Partial<SemanticSearchResponse> = {}): SemanticSearchResponse {
  return {
    q: "sap",
    top_k: 10,
    source: "fts",
    hits: [hit("A"), hit("B")],
    hay_mas: false,
    elapsed_ms: 12,
    interpretacion: {
      texto: "sap",
      terminos: ["sap"],
      ccaa: [],
      importe_min: null,
      importe_max: null,
      en_plazo: false,
      solo_abiertas: false,
      fecha_desde: null,
      fecha_hasta: null,
      orden: "relevancia",
    },
    ...extra,
  };
}

/** El cuerpo de la n-ésima petición de búsqueda. */
function cuerpo(n = -1): Record<string, unknown> {
  const llamada = fetchWithAuth.mock.calls.at(n);
  expect(llamada?.[0]).toBe("/api/v1/search/semantic");
  return JSON.parse((llamada?.[1] as { body: string }).body) as Record<string, unknown>;
}

function montar(searchParams = "") {
  const urls: UrlUpdateEvent[] = [];
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={cliente}>
      <NuqsTestingAdapter searchParams={searchParams} onUrlUpdate={(e) => urls.push(e)} hasMemory>
        {children}
      </NuqsTestingAdapter>
    </QueryClientProvider>
  );
  return { ...renderHook(() => useInvestigador(), { wrapper }), urls };
}

beforeEach(() => {
  window.localStorage.clear();
  cuenta.consultas = [];
  fetchWithAuth.mockReset().mockResolvedValue(respuesta());
  registrarEvento.mockReset();
  useAsistente.getState().reiniciar();
  ambito.ccaas = [];
  ambito.tecnologias = [];
  ambito.rango = { desde: null, hasta: null };
});

afterEach(cleanup);

describe("la consulta vive en la URL", () => {
  it("en blanco no pide nada y enseña el vacío", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.models).toEqual(["modelo-a"]));

    expect(result.current.showEmpty).toBe(true);
    expect(result.current.searchResults).toBeNull();
    expect(fetchWithAuth).not.toHaveBeenCalled();
  });

  it("buscar la escribe en la URL, como una entrada del historial", async () => {
    const { result, urls } = montar();

    act(() => result.current.setTexto("  licencias sap  "));
    act(() => result.current.submit());

    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    expect(urls.at(-1)?.searchParams.get("consulta")).toBe("licencias sap");
    expect(urls.at(-1)?.options.history).toBe("push");
    expect(result.current.consulta).toBe("licencias sap");
    expect(result.current.texto).toBe("licencias sap");
    expect(result.current.showEmpty).toBe(false);
  });

  it("con la consulta ya en la URL busca al montar, y rellena la caja", async () => {
    const { result } = montar("?consulta=baja+temeraria");

    expect(result.current.texto).toBe("baja temeraria");
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(cuerpo().q).toBe("baja temeraria");
    // Recargar o volver no despierta al asistente: no hay gesto que lo pida.
    expect(pedido()).toBeNull();
    expect(useAsistente.getState().abierto).toBe(false);
  });

  it("la petición lleva lo que la búsqueda necesita", async () => {
    const { result } = montar();

    act(() => result.current.submit("licencias sap"));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(cuerpo()).toEqual({ q: "licencias sap", top_k: 10, alpha: 0.7, interpretar: true });
    expect(fetchWithAuth.mock.calls[0][1].method).toBe("POST");
  });

  it("repetir la misma consulta vuelve a pedirla", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));

    act(() => result.current.submit("sap"));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
  });

  it("el evento de búsqueda se emite al pedir, sin el término", async () => {
    fetchWithAuth.mockResolvedValue(respuesta({ hits: [] }));
    const { result } = montar();

    act(() => result.current.submit("algo que no existe"));

    await waitFor(() => expect(registrarEvento).toHaveBeenCalledTimes(1));
    expect(registrarEvento).toHaveBeenCalledWith("busqueda_realizada", {
      superficie: "investigador",
      con_resultados: "no",
    });
    expect(JSON.stringify(registrarEvento.mock.calls)).not.toContain("algo que no existe");
  });

  it("repetir la consulta dice que está buscando aunque ya haya lista", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    let responder: (r: SemanticSearchResponse) => void = () => {};
    fetchWithAuth.mockReturnValueOnce(new Promise((r) => (responder = r)));

    act(() => result.current.submit("sap"));

    await waitFor(() => expect(result.current.buscando).toBe(true));
    // La lista sigue: no es un esqueleto, es «Buscando…» en el botón.
    expect(result.current.loading).toBe(false);
    act(() => responder(respuesta()));
    await waitFor(() => expect(result.current.buscando).toBe(false));
  });

  it("un fallo se enseña y se puede reintentar", async () => {
    fetchWithAuth.mockRejectedValueOnce(new Error("503"));
    const { result } = montar();

    act(() => result.current.submit("sap"));
    await waitFor(() => expect(result.current.error).toBeInstanceOf(Error));
    expect(result.current.searchResults).toBeNull();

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

  it("una consulta que falla no entra en «Recientes»", async () => {
    fetchWithAuth.mockRejectedValueOnce(new Error("422"));
    const { result } = montar();

    act(() => result.current.submit("una consulta rota"));
    await waitFor(() => expect(result.current.error).toBeInstanceOf(Error));

    expect(result.current.history).toEqual([]);
  });

  it("«Resultados» cambia la petición", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));

    act(() => result.current.updateConfig({ topK: 25 }));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(cuerpo().top_k).toBe(25);
  });

  it("con ajustes guardados, una recarga pide una sola vez y con ellos", async () => {
    window.localStorage.setItem("lsap:v1:investigador_config", JSON.stringify({ topK: 30 }));

    montar("?consulta=sap");

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(cuerpo().top_k).toBe(30);
    await new Promise((r) => setTimeout(r, 20));
    expect(fetchWithAuth).toHaveBeenCalledTimes(1);
  });
});

describe("el ámbito", () => {
  beforeEach(() => {
    ambito.ccaas = ["Madrid", "Cataluña"];
    ambito.tecnologias = ["SAP"];
    ambito.rango = { desde: "2026-01-01", hasta: null };
  });

  it("se aplica de serie: viajan todos los valores y se ven como chips", async () => {
    const { result } = montar("?consulta=sap");

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(cuerpo()).toMatchObject({
      ccaa: ["Madrid", "Cataluña"],
      tecnologia: ["SAP"],
      fecha_desde: "2026-01-01",
    });
    expect(cuerpo()).not.toHaveProperty("fecha_hasta");
    expect(result.current.ambito).toEqual(["Madrid", "Cataluña", "SAP", "1 ene 2026 → …"]);
    expect(result.current.filtros.ccaa).toEqual(["Madrid", "Cataluña"]);
  });

  it("sin aplicarlo no viaja, pero se sigue sabiendo que la barra lo tiene puesto", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));

    act(() => result.current.updateConfig({ aplicarAmbito: false }));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(cuerpo()).not.toHaveProperty("ccaa");
    expect(cuerpo()).not.toHaveProperty("fecha_desde");
    expect(result.current.filtros).toEqual({});
    expect(result.current.ambito).toContain("Madrid");
  });
});

describe("lo entendido de la frase", () => {
  it("llega de la respuesta", async () => {
    fetchWithAuth.mockResolvedValue(
      respuesta({ interpretacion: { ...respuesta().interpretacion, ccaa: ["Andalucía"] } }),
    );
    const { result } = montar("?consulta=sap+en+Andalucía");

    await waitFor(() => expect(result.current.interpretacion?.ccaa).toEqual(["Andalucía"]));
    expect(result.current.talCual).toBe(false);
  });

  it("«tal cual» vuelve a buscar sin interpretar, y queda en la URL", async () => {
    const { result, urls } = montar("?consulta=sap+en+Andalucía");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));

    act(() => result.current.buscarTalCual());

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(cuerpo().interpretar).toBe(false);
    expect(urls.at(-1)?.searchParams.get("tal_cual")).toBe("1");
    expect(result.current.talCual).toBe(true);

    act(() => result.current.leerFrase());
    await waitFor(() => expect(result.current.talCual).toBe(false));
    expect(urls.at(-1)?.searchParams.has("tal_cual")).toBe(false);
  });

  it("cada filtro se quita por separado, se acumula en la URL y se recupera", async () => {
    const { result, urls } = montar("?consulta=sap+en+Andalucía+en+plazo");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(cuerpo()).not.toHaveProperty("omitir");

    act(() => result.current.quitarFiltro("lugar"));
    await waitFor(() => expect(cuerpo().omitir).toEqual(["lugar"]));
    act(() => result.current.quitarFiltro("en_plazo"));
    await waitFor(() => expect(cuerpo().omitir).toEqual(["lugar", "en_plazo"]));

    expect(cuerpo().interpretar).toBe(true);
    expect(urls.at(-1)?.searchParams.get("sin")).toBe("lugar,en_plazo");
    expect(result.current.hayQuitados).toBe(true);

    act(() => result.current.leerFrase());
    await waitFor(() => expect(result.current.hayQuitados).toBe(false));
  });

  it("un filtro inventado en la URL no llega a la API", async () => {
    montar("?consulta=sap&sin=lugar,loquesea&orden=azar");

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(cuerpo().omitir).toEqual(["lugar"]);
    expect(cuerpo()).not.toHaveProperty("orden");
  });

  it("una consulta nueva vuelve a leer la frase", async () => {
    const { result, urls } = montar("?consulta=sap&tal_cual=1&sin=lugar&orden=plazo");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(cuerpo().interpretar).toBe(false);

    act(() => result.current.submit("oracle en Madrid"));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(cuerpo().interpretar).toBe(true);
    expect(cuerpo()).not.toHaveProperty("omitir");
    expect(cuerpo()).not.toHaveProperty("orden");
    for (const p of ["tal_cual", "sin", "orden"]) expect(urls.at(-1)?.searchParams.has(p)).toBe(false);
  });
});

describe("el orden y el total", () => {
  it("reordenar pide la búsqueda entera, con la lista a la vista y sin contar como otra", async () => {
    fetchWithAuth.mockResolvedValue(respuesta({ total: 522 }));
    const { result, urls } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.total).toBe(522));
    expect(result.current.orden).toBe("relevancia");

    act(() => result.current.ordenar("plazo"));

    await waitFor(() => expect(cuerpo().orden).toBe("plazo"));
    expect(result.current.searchResults).toHaveLength(2);
    expect(result.current.orden).toBe("plazo");
    expect(urls.at(-1)?.searchParams.get("orden")).toBe("plazo");
    expect(registrarEvento).toHaveBeenCalledTimes(1);
  });

  it("sin elegir, el orden es el que decía la frase", async () => {
    fetchWithAuth.mockResolvedValue(
      respuesta({ interpretacion: { ...respuesta().interpretacion, orden: "recientes" } }),
    );
    const { result } = montar("?consulta=últimas+de+sap");

    await waitFor(() => expect(result.current.orden).toBe("recientes"));
    expect(cuerpo()).not.toHaveProperty("orden");
  });

  it("si la API no contó, no hay total que enseñar", async () => {
    const { result } = montar("?consulta=sap");

    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    expect(result.current.total).toBeNull();
  });
});

describe("«Tipo de coincidencia»", () => {
  it("no se ofrece mientras ninguna respuesta combine significado y texto", async () => {
    const { result } = montar("?consulta=sap");

    await waitFor(() => expect(result.current.searchSource).toBe("fts"));
    expect(result.current.fusionDisponible).toBe(false);
  });

  it("aparece con la primera respuesta que sí combina, y se queda", async () => {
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

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    const estado = useAsistente.getState();
    expect(estado.abierto).toBe(true);
    expect(pedido()).toMatchObject({ tipo: "pregunta", texto: "¿Qué es un PCAP?", nueva: true });
    expect(estado.contexto).toEqual({ expedientes: [], origen: "investigador" });
    expect(estado.opciones).toEqual({ model: undefined, topK: 10, extras: {} });
  });

  it("unas palabras sueltas solo se buscan", async () => {
    const { result } = montar();

    act(() => result.current.submit("licencias sap"));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));
    expect(pedido()).toBeNull();
    expect(useAsistente.getState().abierto).toBe(false);
  });

  it("«Resultados» no se manda al asistente por encima de lo que admite", async () => {
    const { result } = montar();
    act(() => result.current.updateConfig({ topK: 50, model: "modelo-a" }));

    act(() => result.current.preguntar("¿y el plazo?"));

    expect(useAsistente.getState().opciones).toMatchObject({ topK: 20, model: "modelo-a" });
    // Una pregunta de seguimiento continúa la conversación.
    expect(pedido()).toMatchObject({ texto: "¿y el plazo?", nueva: false });
  });

  it("el ámbito y «tal cual» viajan también al asistente", async () => {
    ambito.ccaas = ["Madrid"];
    const { result } = montar("?consulta=sap&tal_cual=1");

    act(() => result.current.preguntar("¿cuál es la mayor?"));

    expect(useAsistente.getState().opciones).toMatchObject({ extras: { ccaa: ["Madrid"], interpretar: false } });
  });

  it("los filtros quitados tampoco se le aplican al asistente", async () => {
    const { result } = montar("?consulta=sap+en+Madrid&sin=lugar");

    act(() => result.current.preguntar("¿cuál es la mayor?"));

    expect(useAsistente.getState().opciones).toMatchObject({ extras: { omitir: ["lugar"] } });
  });

  it("una pregunta nueva desde la caja no hereda el «tal cual» de la consulta anterior", async () => {
    // Visto en el navegador: la lista de la consulta nueva se buscaba leyendo
    // los filtros de la frase y su respuesta, sin leerlos.
    const { result } = montar("?consulta=sap+en+Madrid&tal_cual=1");
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(1));

    act(() => result.current.submit("¿Qué hay abierto en Galicia?"));

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(cuerpo().interpretar).toBe(true);
    expect(useAsistente.getState().opciones).toMatchObject({ extras: {} });
    expect(useAsistente.getState().contexto.expedientes).toEqual([]);
  });

  it("una pregunta vacía no se manda", () => {
    const { result } = montar();

    act(() => result.current.preguntar("   "));

    expect(pedido()).toBeNull();
  });

  it("los resultados marcados son el alcance de la siguiente pregunta", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));

    act(() => result.current.alternarSeleccion(hit("A")));
    act(() => result.current.alternarSeleccion(hit("B", { titulo: null })));
    expect(result.current.seleccion).toEqual([
      { id: "A", titulo: "Título A" },
      { id: "B", titulo: "B" },
    ]);
    // Marcar ya es el contexto del asistente, con los ajustes del Investigador.
    expect(useAsistente.getState().contexto).toEqual({ expedientes: result.current.seleccion, origen: "investigador" });
    expect(useAsistente.getState().opciones).toMatchObject({ topK: 10 });

    act(() => result.current.preguntar("compara los plazos", { nueva: true }));

    expect(pedido()).toMatchObject({ texto: "compara los plazos", nueva: true });
    expect(useAsistente.getState().contexto.expedientes.map((e) => e.id)).toEqual(["A", "B"]);
  });

  it("«Preguntar por lo marcado» abre el asistente sobre ellos, sin preguntar nada aún", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    act(() => result.current.alternarSeleccion(hit("A")));

    act(() => result.current.abrirAsistente());

    expect(useAsistente.getState().abierto).toBe(true);
    expect(pedido()).toBeNull();
    expect(useAsistente.getState().contexto.expedientes.map((e) => e.id)).toEqual(["A"]);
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

  it("lo marcado en una ficha no cuenta como selección del Investigador", () => {
    useAsistente.getState().abrir({ contexto: { expedientes: [{ id: "Z", titulo: "Otra" }], origen: "ficha" } });

    const { result } = montar();

    expect(result.current.seleccion).toEqual([]);
  });

  it("una consulta nueva suelta lo marcado: era de la lista anterior", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    act(() => result.current.alternarSeleccion(hit("A")));

    act(() => result.current.submit("oracle"));

    await waitFor(() => expect(result.current.seleccion).toEqual([]));
  });

  it("repetir la misma consulta no suelta lo marcado: la lista es la misma", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    act(() => result.current.alternarSeleccion(hit("A")));

    act(() => result.current.submit("sap"));
    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));

    expect(result.current.seleccion.map((s) => s.id)).toEqual(["A"]);
  });

  it("cambiar los ajustes con el asistente abierto los lleva a la siguiente pregunta", async () => {
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.searchResults).toHaveLength(2));
    act(() => result.current.alternarSeleccion(hit("A")));
    expect(useAsistente.getState().opciones).toMatchObject({ model: undefined });

    act(() => result.current.updateConfig({ model: "modelo-a" }));
    act(() => result.current.buscarTalCual());

    await waitFor(() =>
      expect(useAsistente.getState().opciones).toMatchObject({
        model: "modelo-a",
        extras: { interpretar: false },
      }),
    );
  });

  it("los ajustes no pisan el contexto que puso otra pantalla", async () => {
    useAsistente.getState().abrir({
      contexto: { expedientes: [{ id: "Z", titulo: "Otra" }], origen: "ficha" },
      opciones: { model: "de-la-ficha" },
    });
    const { result } = montar();

    act(() => result.current.updateConfig({ model: "modelo-a" }));

    await waitFor(() => expect(result.current.config.model).toBe("modelo-a"));
    expect(useAsistente.getState().opciones).toMatchObject({ model: "de-la-ficha" });
  });

  it("sin consulta la pantalla está vacía aunque haya conversación: la conversación vive en el asistente", () => {
    useAsistente.getState().abrir({ pregunta: "hola" });

    const { result } = montar();

    expect(result.current.showEmpty).toBe(true);
  });
});

describe("«Mostrar más»", () => {
  it("pide la misma búsqueda con la tanda siguiente, sin perder la lista mientras llega", async () => {
    fetchWithAuth.mockResolvedValueOnce(respuesta({ hay_mas: true }));
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.mostrarMas).not.toBeNull());
    let responder: (r: SemanticSearchResponse) => void = () => {};
    fetchWithAuth.mockReturnValueOnce(new Promise((r) => (responder = r)));

    act(() => result.current.mostrarMas?.());

    await waitFor(() => expect(fetchWithAuth).toHaveBeenCalledTimes(2));
    expect(cuerpo().top_k).toBe(20);
    expect(result.current.searchResults).toHaveLength(2);
    expect(result.current.cargandoMas).toBe(true);
    expect(result.current.loading).toBe(false);

    act(() => responder(respuesta({ hits: [hit("A"), hit("B"), hit("C")] })));
    await waitFor(() => expect(result.current.searchResults).toHaveLength(3));
    expect(result.current.mostrarMas).toBeNull();
    // No es otra búsqueda: el embudo la cuenta una vez.
    expect(registrarEvento).toHaveBeenCalledTimes(1);
  });

  it("una consulta nueva vuelve a la primera tanda", async () => {
    fetchWithAuth.mockResolvedValue(respuesta({ hay_mas: true }));
    const { result } = montar("?consulta=sap");
    await waitFor(() => expect(result.current.mostrarMas).not.toBeNull());
    act(() => result.current.mostrarMas?.());
    await waitFor(() => expect(cuerpo().top_k).toBe(20));

    act(() => result.current.submit("oracle"));

    await waitFor(() => expect(cuerpo().q).toBe("oracle"));
    expect(cuerpo().top_k).toBe(10);
  });
});
