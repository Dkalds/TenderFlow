/**
 * CU-23. Preguntar al Investigador: qué se manda, y qué no vuelve a pasar por la IA.
 *
 * La URL y la caché son las reales; se dobla la red. Con la función apagada
 * manda `use-investigador.test.tsx`, que no sabe que esto existe.
 */

import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { NuqsTestingAdapter } from "nuqs/adapters/testing";

const PREGUNTAR = "/api/v1/investigador/preguntar";
const PALABRAS = "/api/v1/search/semantic";

const fetchWithAuth = vi.hoisted(() => vi.fn());
const estado = vi.hoisted(() => ({ activo: true as boolean | Error | Promise<{ activo: boolean }> }));
vi.mock("@/lib/api-client", () => ({
  fetchWithAuth,
  apiGet: vi.fn((ruta: string) => {
    if (ruta !== "/api/v1/investigador/preguntar") return Promise.resolve({ consultas: [] });
    if (estado.activo instanceof Promise) return estado.activo;
    return estado.activo instanceof Error ? Promise.reject(estado.activo) : Promise.resolve({ activo: estado.activo });
  }),
  apiMutate: vi.fn((_m: string, _r: string, cuerpo: { consulta: string }) =>
    Promise.resolve({ consultas: [cuerpo.consulta] }),
  ),
}));
const registrarEvento = vi.hoisted(() => vi.fn());
vi.mock("@/lib/analytics", () => ({ registrarEvento }));
vi.mock("@/lib/filters", () => ({
  useFilters: () => ({ ccaas: ["Madrid"], tecnologias: [], rango: { desde: null, hasta: null } }),
}));
vi.mock("@/hooks/use-ask", () => ({ useAskModels: () => ({ data: [] }) }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: 1 }, isAuthenticated: true }) }));

import { useInvestigador } from "../_hooks/use-investigador";
import { useAsistente } from "@/lib/asistente-store";

const DEFENSA = { tecnologias: ["SAP"], ministerio: "Ministerio de Defensa", baja_min: 20 };
const contrato = (id: string) => ({ id_externo: id, titulo: id, dudas: [], adjudicatarias: [] });

let respuestas: Record<string, unknown>[];

/** Los cuerpos mandados a una ruta, en orden. */
function mandado(ruta: string): Record<string, unknown>[] {
  return fetchWithAuth.mock.calls
    .filter(([r]) => r === ruta)
    .map(([, init]) => JSON.parse((init as { body: string }).body) as Record<string, unknown>);
}

function montar(searchParams = "") {
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderHook(() => useInvestigador(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={cliente}>
        <NuqsTestingAdapter searchParams={searchParams} hasMemory>
          {children}
        </NuqsTestingAdapter>
      </QueryClientProvider>
    ),
  });
}

async function preguntar(result: { current: ReturnType<typeof useInvestigador> }, frase: string) {
  await waitFor(() => expect(result.current.preguntas.activas).toBe(true));
  act(() => result.current.setTexto(frase));
  act(() => result.current.submit());
  await waitFor(() => expect(result.current.preguntas.respuesta ?? result.current.searchResults).not.toBeNull());
}

beforeEach(() => {
  window.localStorage.clear();
  estado.activo = true;
  respuestas = [];
  fetchWithAuth.mockReset();
  fetchWithAuth.mockImplementation((ruta: string) =>
    Promise.resolve(
      ruta === PALABRAS
        ? { q: "", top_k: 10, source: "fts", hits: [], hay_mas: false, elapsed_ms: 1, total: 0 }
        : { salida: "resultado", ficha: DEFENSA, contratos: [contrato("A")], total: 1, ...respuestas.shift() },
    ),
  );
});
afterEach(() => {
  cleanup();
  registrarEvento.mockReset();
  useAsistente.setState({ abierto: false, pedido: null });
});

describe("preguntar", () => {
  it("la frase va sola a la IA, y ni la busca por palabras ni despierta al asistente", async () => {
    const { result } = montar();
    await preguntar(result, "¿qué hay de SAP en defensa?");
    expect(mandado(PREGUNTAR)).toEqual([{ frase: "¿qué hay de SAP en defensa?", limite: 20 }]);
    expect(mandado(PALABRAS)).toEqual([]);
    expect(useAsistente.getState().abierto).toBe(false);
    expect(result.current.preguntas.contratos.map((c) => c.id_externo)).toEqual(["A"]);
    expect(registrarEvento).toHaveBeenCalledWith("busqueda_realizada", {
      superficie: "investigador",
      con_resultados: "si",
    });
  });

  it("la siguiente frase parte de la ficha en pantalla y de lo ya preguntado", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    await preguntar(result, "¿y solo en Madrid?");
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(2));
    expect(mandado(PREGUNTAR)[1]).toEqual({
      frase: "¿y solo en Madrid?",
      anteriores: ["SAP en defensa"],
      ficha: DEFENSA,
      limite: 20,
    });
    expect(result.current.preguntas.anteriores).toEqual(["SAP en defensa"]);
  });

  it("si la frase era otra pregunta, ni sigue a la de antes ni la arrastra", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    respuestas = [{ otra_pregunta: true, ficha: { tecnologias: ["ORACLE"] } }];
    await preguntar(result, "contratos de Oracle");
    await waitFor(() => expect(result.current.preguntas.ficha).toEqual({ tecnologias: ["ORACLE"] }));
    expect(result.current.preguntas.anteriores).toEqual([]);
    expect(result.current.history).toContain("contratos de Oracle");
    act(() => result.current.preguntas.corregir({ tecnologias: ["ORACLE"], ccaa: ["Madrid"] }));
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(3));
    await waitFor(() => expect(result.current.buscando).toBe(false));
    expect(result.current.preguntas.anteriores).toEqual([]);
    await preguntar(result, "¿y en 2025?");
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(4));
    expect(mandado(PREGUNTAR)[3].anteriores).toEqual(["contratos de Oracle"]);
  });

  it("recuerda cinco frases como mucho, que es lo que admite la API", async () => {
    const { result } = montar();
    for (let i = 1; i <= 7; i += 1) {
      await preguntar(result, `pregunta ${i}`);
      await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(i));
      await waitFor(() => expect(result.current.buscando).toBe(false));
    }
    expect(mandado(PREGUNTAR)[6].anteriores).toEqual(["2", "3", "4", "5", "6"].map((n) => `pregunta ${n}`));
  });

  it("un ejemplo o una reciente empieza de cero", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    act(() => result.current.submit("Oracle en sanidad"));
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(2));
    expect(mandado(PREGUNTAR)[1]).toEqual({ frase: "Oracle en sanidad", limite: 20 });
  });

  it.each([true, false])("lo enviado antes de saber si está encendido (%s) espera, y sale una vez", async (activo) => {
    let responder = (_: { activo: boolean }) => {};
    estado.activo = new Promise((resolve) => (responder = resolve));
    const { result } = montar();
    act(() => result.current.submit("¿Qué es un PCAP?"));
    expect(result.current.buscando).toBe(true);
    expect(useAsistente.getState().abierto).toBe(false);
    await act(async () => responder({ activo }));
    await waitFor(() => expect(result.current.buscando).toBe(false));
    expect(mandado(PREGUNTAR)).toHaveLength(activo ? 1 : 0);
    expect(mandado(PALABRAS)).toHaveLength(activo ? 0 : 1);
    expect(useAsistente.getState().abierto).toBe(!activo);
  });

  it("si se sale de la pantalla mientras espera, no se envía nada en la siguiente", async () => {
    let responder = (_: { activo: boolean }) => {};
    estado.activo = new Promise((resolve) => (responder = resolve));
    const { result, unmount } = montar();
    act(() => result.current.submit("¿Qué es un PCAP?"));
    unmount();
    await act(async () => responder({ activo: false }));
    expect(useAsistente.getState().abierto).toBe(false);
  });

  it("al corregir tras un «no se publica», se espera la respuesta: no se deja esa a la vista", async () => {
    respuestas = [
      {},
      { salida: "sin_datos", motivo: "No se publica.", ficha: null, contratos: [], total: 0 },
      { ficha: { tecnologias: ["SAP"] } },
    ];
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    await preguntar(result, "¿cuánto cobran sus consultores?");
    await waitFor(() => expect(result.current.preguntas.respuesta?.salida).toBe("sin_datos"));
    act(() => result.current.preguntas.corregir({ tecnologias: ["SAP"] }));
    expect(result.current.preguntas.respuesta).toBeNull();
    await waitFor(() => expect(result.current.preguntas.respuesta?.salida).toBe("resultado"));
  });

  it("volver a una frase no la lee otra vez, salvo que entonces fallara la IA", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      respuestas = [{}, { salida: "palabras", motivo: "ia_no_disponible", ficha: null, contratos: [], total: 0 }];
      const { result } = montar();
      const alVolver = async (frase: string) => {
        await preguntar(result, frase);
        await waitFor(() => expect(result.current.buscando).toBe(false));
        act(() => result.current.preguntas.nueva());
        vi.setSystemTime(Date.now() + 6 * 60_000);
        await preguntar(result, frase);
        await waitFor(() => expect(result.current.buscando).toBe(false));
        act(() => result.current.preguntas.nueva());
        return mandado(PREGUNTAR).filter((c) => c.frase === frase).length;
      };
      expect(await alVolver("SAP en defensa")).toBe(1);
      expect(await alVolver("Oracle en sanidad")).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("tras un «no se publica», los filtros de los que partirá la siguiente siguen a la vista", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    respuestas = [{ salida: "sin_datos", motivo: "No se publica.", ficha: null, contratos: [], total: 0 }];
    await preguntar(result, "¿cuánto cobran sus consultores?");
    await waitFor(() => expect(result.current.preguntas.respuesta?.salida).toBe("sin_datos"));
    expect(result.current.preguntas.ficha).toEqual(DEFENSA);
  });

  it("lo que cayó a palabras no deja filtros ocultos para la siguiente", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    respuestas = [{ salida: "palabras", motivo: "atajo", ficha: null, contratos: [], total: 0 }];
    await preguntar(result, "Oracle");
    await waitFor(() => expect(result.current.preguntas.modo).toBe("palabras"));
    await preguntar(result, "contratos de Navantia");
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(3));
    expect(mandado(PREGUNTAR)[2]).toEqual({ frase: "contratos de Navantia", limite: 20 });
  });

  it("«Nueva pregunta» vacía la pantalla", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    act(() => result.current.preguntas.nueva());
    expect(result.current.showEmpty).toBe(true);
    expect(result.current.texto).toBe("");
    await preguntar(result, "Oracle");
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(2));
    expect(mandado(PREGUNTAR)[1]).toEqual({ frase: "Oracle", limite: 20 });
  });
});

describe("corregir", () => {
  it("quitar un filtro manda la ficha sin la frase, y la frase siguiente no lo recupera", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    const sinDefensa = { tecnologias: ["SAP" as const], baja_min: 20 };
    respuestas = [{ ficha: sinDefensa, contratos: [contrato("B")] }];
    act(() => result.current.preguntas.corregir(sinDefensa));
    // La lista de antes sigue a la vista mientras llega la corregida, con los filtros nuevos.
    expect(result.current.preguntas.ficha).toEqual(sinDefensa);
    expect(result.current.preguntas.contratos.map((c) => c.id_externo)).toEqual(["A"]);
    await waitFor(() => expect(result.current.preguntas.contratos.map((c) => c.id_externo)).toEqual(["B"]));
    // La frase va como anterior: la API no la vuelve a leer, pero sigue avisando de lo que no filtra.
    expect(mandado(PREGUNTAR)[1]).toEqual({ ficha: sinDefensa, anteriores: ["SAP en defensa"], limite: 20 });

    await preguntar(result, "¿y solo en Madrid?");
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(3));
    expect(mandado(PREGUNTAR)[2]).toMatchObject({ frase: "¿y solo en Madrid?", ficha: sinDefensa });
  });

  it("quitar el último filtro pide todos los contratos, no vuelve a leer la frase", async () => {
    const { result } = montar();
    await preguntar(result, "SAP");
    act(() => result.current.preguntas.corregir({}));
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(2));
    expect(mandado(PREGUNTAR)[1]).toEqual({ ficha: {}, anteriores: ["SAP"], limite: 20 });
  });

  it("«Mostrar más» pide la tanda siguiente de la misma ficha, sin IA", async () => {
    const { result } = montar();
    respuestas = [{ total: 2 }, { total: 2, contratos: [contrato("B")] }];
    await preguntar(result, "SAP en defensa");
    act(() => result.current.preguntas.mostrarMas?.());
    await waitFor(() => expect(result.current.preguntas.contratos.map((c) => c.id_externo)).toEqual(["A", "B"]));
    expect(mandado(PREGUNTAR)[1]).toEqual({ ficha: DEFENSA, desde: 1, limite: 20 });
    expect(result.current.preguntas.mostrarMas).toBeNull();
  });

  it("si «Mostrar más» falla, reintentar pide esa tanda y no vuelve a leer la frase", async () => {
    const { result } = montar();
    respuestas = [{ total: 2 }];
    await preguntar(result, "SAP en defensa");
    fetchWithAuth.mockRejectedValueOnce(new Error("500"));
    act(() => result.current.preguntas.mostrarMas?.());
    await waitFor(() => expect(result.current.preguntas.error).not.toBeNull());
    expect(result.current.preguntas.contratos).toHaveLength(1);
    act(() => result.current.preguntas.reintentar());
    await waitFor(() => expect(mandado(PREGUNTAR)).toHaveLength(3));
    expect(mandado(PREGUNTAR)[2]).toEqual({ ficha: DEFENSA, desde: 1, limite: 20 });
  });
});

describe("el asistente", () => {
  it("responde de los contratos en pantalla: con sus filtros, también los corregidos, y no con el ámbito", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    act(() => result.current.abrirAsistente());
    expect(useAsistente.getState().opciones.extras).toEqual({ ficha: DEFENSA });
    expect(result.current.corpus).toEqual({ ficha: DEFENSA });

    // Abierto, sigue a la pantalla sin volver a abrirlo.
    act(() => result.current.preguntas.corregir({ tecnologias: ["SAP"] }));
    await waitFor(() => expect(useAsistente.getState().opciones.extras).toEqual({ ficha: { tecnologias: ["SAP"] } }));
  });

  it("sin filtros, o con la lista de palabras, responde de todas", async () => {
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    act(() => result.current.preguntas.corregir({}));
    await waitFor(() => expect(result.current.corpus).not.toHaveProperty("ficha"));

    act(() => result.current.preguntas.comoPalabras());
    await waitFor(() => expect(result.current.preguntas.modo).toBe("palabras"));
    expect(result.current.corpus).not.toHaveProperty("ficha");
  });
});

describe("la dirección", () => {
  it("al recargar una ficha corregida no pasa por la IA", async () => {
    const ficha = encodeURIComponent(JSON.stringify({ tecnologias: ["SAP"] }));
    const { result } = montar(`?consulta=SAP%20en%20defensa&ficha=${ficha}&corregida=1`);
    await waitFor(() => expect(result.current.preguntas.respuesta).not.toBeNull());
    expect(mandado(PREGUNTAR)).toEqual([
      { ficha: { tecnologias: ["SAP"] }, anteriores: ["SAP en defensa"], limite: 20 },
    ]);
  });
});

describe("buscar como palabras", () => {
  it("no manda la frase a la IA ni al asistente", async () => {
    const { result } = montar();
    await waitFor(() => expect(result.current.preguntas.activas).toBe(true));
    act(() => result.current.setTexto("¿licencias SAP?"));
    act(() => result.current.preguntas.comoPalabras());
    await waitFor(() => expect(result.current.searchResults).not.toBeNull());
    expect(mandado(PREGUNTAR)).toEqual([]);
    expect(mandado(PALABRAS)[0]).toMatchObject({ q: "¿licencias SAP?", ccaa: ["Madrid"] });
    expect(useAsistente.getState().abierto).toBe(false);
    expect(result.current.preguntas.modo).toBe("palabras");
  });

  it("al volver a preguntar no queda nada de la lista de palabras", async () => {
    const { result } = montar("?consulta=SAP%20en%20defensa&palabras=1");
    await waitFor(() => expect(result.current.searchResults).not.toBeNull());
    act(() => result.current.submit());
    await waitFor(() => expect(result.current.preguntas.respuesta).not.toBeNull());
    expect(result.current.searchResults).toBeNull();
    expect(mandado(PREGUNTAR)).toEqual([{ frase: "SAP en defensa", limite: 20 }]);
  });

  it("si la IA no está, se busca por palabras y se dice por qué", async () => {
    respuestas = [{ salida: "palabras", motivo: "ia_no_disponible", ficha: null, contratos: [], total: 0 }];
    const { result } = montar();
    await preguntar(result, "SAP en defensa");
    await waitFor(() => expect(result.current.searchResults).not.toBeNull());
    expect(mandado(PALABRAS)[0]).toMatchObject({ q: "SAP en defensa" });
    expect(result.current.preguntas.caida).toBe("ia_no_disponible");
  });

  it("una pregunta sin dato no se convierte en una lista de palabras", async () => {
    respuestas = [{ salida: "sin_datos", motivo: "No se publica.", ficha: null, contratos: [], total: 0 }];
    const { result } = montar();
    await preguntar(result, "cuánto cobra un consultor de Indra");
    expect(result.current.preguntas.respuesta?.salida).toBe("sin_datos");
    expect(mandado(PALABRAS)).toEqual([]);
  });
});

describe("apagado", () => {
  it.each([false, new Error("500")])("con el estado %s se busca como siempre", async (activo) => {
    estado.activo = activo;
    const { result } = montar("?consulta=SAP%20en%20defensa");
    await waitFor(() => expect(result.current.searchResults).not.toBeNull());
    expect(mandado(PREGUNTAR)).toEqual([]);
    expect(result.current.preguntas.activas).toBe(false);
  });
});
