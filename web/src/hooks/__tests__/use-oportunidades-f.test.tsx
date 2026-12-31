/**
 * Etiquetas, kit de presentación, tareas, cartera, plantilla y ficha del
 * expediente: qué pide cada hook, con qué organización, y qué hace con la caché.
 */
import { act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useCambiarEtiqueta, useEtiquetasDe } from "@/hooks/use-etiquetas";
import { useLicitacion, useMarco } from "@/hooks/use-licitacion";
import { resumenKit, useAsignarKitItem, usePursuitKit } from "@/hooks/use-pursuit-kit";
import { useActualizarTarea, useCrearTarea } from "@/hooks/use-pursuit-tasks";
import { useTenderFactSheet, useTenderFactSheetExtraction } from "@/hooks/use-tender-fact-sheet";
import { useCartera } from "@/hooks/use-cartera";
import { filasATareas, tareasAFilas } from "@/hooks/use-plantilla-tareas";
import { fichaKeys, licitacionKeys, organizationKeys, pursuitKeys, simuladorKeys } from "@/lib/query-keys";
import { registrarEvento } from "@/lib/analytics";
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
} from "./entorno";

vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), tramoDeItems: vi.fn(() => "1-5") }));

const KIT = {
  licitacion_id: "L1",
  sin_extraccion: false,
  estado_ficha: "extraida",
  items: [
    { clave: "0:deuc", nombre: "DEUC", sobre: "sobre_a", listo: true },
    { clave: "1:garantia", nombre: "Garantía", sobre: "sobre_a", listo: false },
  ],
};

beforeEach(() => elegirOrganizacion(7));

describe("etiquetas", () => {
  it("pide las etiquetas de toda la lista en una sola petición y con la organización", async () => {
    const fetchMock = servir(() => ({ por_objeto: { "3": [{ id: 1, nombre: "Q4", color: "#64748b" }] } }), [org(7)]);

    const { result } = montar(() => useEtiquetasDe("oportunidad", ["3", "4", "3"]));
    await waitFor(() => expect(result.current.data?.["3"]?.[0].nombre).toBe("Q4"));

    expect(pedidas(fetchMock, "/etiquetas")).toEqual(["POST /api/v1/etiquetas/por-objeto?organization_id=7"]);
    expect(cuerpos(fetchMock, "POST")).toEqual([{ objeto_tipo: "oportunidad", objeto_ids: ["3", "4"] }]);
  });

  it("con más de 200 objetos parte la petición y junta las respuestas: ninguno se queda sin etiquetas", async () => {
    const lotes: string[][] = [];
    servir(
      (_url, _metodo, init) => {
        const { objeto_ids } = JSON.parse(String(init?.body)) as { objeto_ids: string[] };
        lotes.push(objeto_ids);
        return { por_objeto: Object.fromEntries(objeto_ids.map((id) => [id, [{ id: 1, nombre: `E-${id}` }]])) };
      },
      [org(7)],
    );
    const ids = Array.from({ length: 450 }, (_, i) => `L${i}`);

    const { result } = montar(() => useEtiquetasDe("favorito", ids));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    // El servidor rechaza más de 200 por petición.
    expect(lotes.map((lote) => lote.length)).toEqual([200, 200, 50]);
    expect(Object.keys(result.current.data ?? {})).toHaveLength(450);
    expect(result.current.data?.["L449"]?.[0].nombre).toBe("E-L449");
  });

  it("sin objetos no pide nada", async () => {
    const fetchMock = servir(() => ({}), [org(7)]);
    montar(() => useEtiquetasDe("favorito", []));
    await new Promise((r) => setTimeout(r, 20));
    expect(pedidas(fetchMock, "/etiquetas")).toEqual([]);
  });

  it("aplicar va a /aplicar y mide sólo el tipo de objeto; quitar va a /quitar y no mide", async () => {
    const fetchMock = servir(() => ({ cambiado: true }), [org(7)]);
    const { result } = montar(() => useCambiarEtiqueta());

    await result.current.mutateAsync({ etiquetaId: 1, objetoTipo: "cuenta", objetoId: "9", aplicar: true });
    await result.current.mutateAsync({ etiquetaId: 1, objetoTipo: "cuenta", objetoId: "9", aplicar: false });

    expect(pedidas(fetchMock, "/etiquetas").map((p) => p.split("?")[0])).toEqual([
      "POST /api/v1/etiquetas/aplicar",
      "POST /api/v1/etiquetas/quitar",
    ]);
    expect(vi.mocked(registrarEvento).mock.calls).toEqual([["etiqueta_aplicada", { objeto: "cuenta" }]]);
  });
});

describe("kit de presentación y tareas", () => {
  it("carga el kit de la oportunidad con la organización activa", async () => {
    const fetchMock = servir(() => KIT, [org(7)]);

    const { result } = montar(() => usePursuitKit(3));
    expect(resumenKit(result.current.data)).toEqual({ listos: 0, total: 0 });
    await waitFor(() => expect(resumenKit(result.current.data)).toEqual({ listos: 1, total: 2 }));

    expect(pedidas(fetchMock, "/kit")).toEqual(["GET /api/v1/pursuits/3/kit?organization_id=7"]);
  });

  it("asignar un documento siembra el kit devuelto e invalida lo que lee la tarea que crea, y nada más", async () => {
    const asignado = { ...KIT, items: [{ ...KIT.items[1], tarea_id: 50, responsable_user_id: 42 }] };
    const fetchMock = servir(() => asignado, [org(7)]);
    const { client, result } = montar(() => useAsignarKitItem(3));
    const afectadas = [
      [...pursuitKeys.tasks(3), 7],
      [...pursuitKeys.detail("3"), 7],
      [...pursuitKeys.agenda, { soloMios: false, tecnologia: null, ccaa: null }, 7],
      [...pursuitKeys.list({}), 7],
      [...pursuitKeys.list({ status: "preparing" }), 7],
      pursuitKeys.direccionCarga(7),
      pursuitKeys.actividad(7, null),
    ];
    const ajenas = [[...pursuitKeys.tasks(99), 7], pursuitKeys.adjuntosPolitica];
    const asignar = lanzar(result.current, { clave: "1:garantia", responsable_user_id: 42 });

    expect(await invalidadasPor(client, [...afectadas, ...ajenas], asignar)).toEqual(afectadas);
    expect(pedidas(fetchMock, "/kit")).toEqual(["POST /api/v1/pursuits/3/kit/responsable?organization_id=7"]);
    expect(client.getQueryData(pursuitKeys.kit(3, 7))).toEqual(asignado);
  });

  it.each([
    ["crear", () => lanzar(useCrearTarea(), { pursuitId: 3, titulo: "Revisar pliego" })],
    ["actualizar", () => lanzar(useActualizarTarea(), { pursuitId: 3, taskId: 99, estado: "hecha" as const })],
  ])("%s una tarea invalida lo que la lee, sin tocar organizaciones ni política", async (_accion, hook) => {
    servir(() => ({ id: 99, pursuit_id: 3, titulo: "Revisar pliego", estado: "hecha" }), [org(7)]);
    const client = crearQueryClientDePrueba();
    client.setQueryData(organizationKeys.all, [org(7)]);
    const { result } = montar(hook, { client });
    const afectadas = [
      [...pursuitKeys.tasks(3), 7],
      pursuitKeys.kit(3, 7),
      [...pursuitKeys.detail("3"), 7],
      [...pursuitKeys.list({}), 7],
      [...pursuitKeys.agenda, {}, 7],
      pursuitKeys.direccionCarga(7),
    ];
    const ajenas = [
      [...pursuitKeys.tasks(8), 7],
      pursuitKeys.kit(8, 7),
      pursuitKeys.adjuntosPolitica,
      organizationKeys.all,
    ];

    expect(await invalidadasPor(client, [...afectadas, ...ajenas], result.current)).toEqual(afectadas);
  });

  it("al terminar una extracción se vuelve a pedir lo que sale de la ficha de ese expediente", async () => {
    // El «¿Cumplo?» y el simulador tienen 5 min de `staleTime`: sin invalidarlos
    // seguían diciendo «sin ficha» o «sin fórmula» con la ficha ya extraída.
    servir(() => ({ running: true }), [org(7)]);
    const client = crearQueryClientDePrueba();
    const estado = ["tender-fact-sheet-estado", "L1"];
    const afectadas = [
      pursuitKeys.kit(3, 7),
      pursuitKeys.checklist(3),
      [...licitacionKeys.checklist("L1"), 7],
      simuladorKeys.detail("L1", [], null),
    ];
    const claves = [...afectadas, simuladorKeys.detail("L2", [], null)];
    const empezar = () => {
      montar(() => useTenderFactSheetExtraction("L1"), { client });
      return waitFor(() => expect(client.getQueryData(estado)).toEqual({ running: true }));
    };
    const terminar = () => {
      act(() => void client.setQueryData(estado, { running: false }));
      return waitFor(() => expect(client.getQueryState(claves[0])?.isInvalidated).toBe(true));
    };

    expect(await invalidadasPor(client, claves, empezar)).toEqual([]);
    expect(await invalidadasPor(client, claves, terminar)).toEqual(afectadas);
  });

  describe("el «sin extraer» que quedó en la caché", () => {
    afterEach(() => vi.useRealTimers());

    /** La ficha vista antes de extraer: 404, y nadie la tiene montada. */
    const conFichaSinExtraer = async () => {
      let extraida = false;
      servir(
        (url) => {
          if (url.includes("/estado")) return { running: true };
          return extraida ? { licitacion_id: "L1", status: "extracted" } : respuesta(404, { detail: "no hay" });
        },
        [org(7)],
      );
      const { client, result, unmount } = montar(() => useTenderFactSheet("L1"));
      await waitFor(() => expect(result.current.isError).toBe(true));
      unmount();
      return { client, extraer: () => void (extraida = true) };
    };

    it("se vuelve a pedir al terminar la extracción, aunque nadie mire la ficha en ese momento", async () => {
      const { client, extraer } = await conFichaSinExtraer();
      const estado = ["tender-fact-sheet-estado", "L1"];
      montar(() => useTenderFactSheetExtraction("L1"), { client });
      await waitFor(() => expect(client.getQueryData(estado)).toEqual({ running: true }));

      extraer();
      act(() => void client.setQueryData(estado, { running: false }));

      await waitFor(() => expect(client.getQueryData(fichaKeys.detail("L1"))).toMatchObject({ status: "extracted" }));
    });

    it("no se da por bueno al volver más tarde: puede haberse extraído en otra pantalla", async () => {
      const { client, extraer } = await conFichaSinExtraer();
      extraer();
      vi.useFakeTimers({ toFake: ["Date"], now: Date.now() + 2 * 60_000 });

      const { result } = montar(() => useTenderFactSheet("L1"), { client });

      await waitFor(() => expect(result.current.data?.status).toBe("extracted"));
    });
  });
});

describe("cartera", () => {
  it("manda la organización activa: sin ella el backend resuelve la personal", async () => {
    const fetchMock = servir(() => [], [org(7)]);

    const { result } = montar(() => useCartera());
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(pedidas(fetchMock, "/cartera")).toEqual(["GET /api/v1/pursuits/cartera?organization_id=7"]);
  });
});

describe("ficha del expediente", () => {
  it("el marco caduca en el acto aunque el QueryClient dé 5 min: quien declara su NIF ve el cambio al volver", async () => {
    servir(() => ({ tipo: "acuerdo_marco", admitidos: [] }), [org(7)]);
    const client = crearQueryClientDePrueba();
    client.setDefaultOptions({ queries: { retry: false, staleTime: 5 * 60_000 } });

    const { result } = montar(() => useMarco("LIC-1"), { client });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const query = client.getQueryCache().find({ queryKey: [...licitacionKeys.marco("LIC-1"), 7] });
    expect(query?.isStale()).toBe(true);
  });

  it("useLicitacion pasa a fetch la señal para cancelar", async () => {
    const fetchMock = servir(() => ({ id_externo: "LIC-1" }));

    const { result } = montar(() => useLicitacion("LIC-1"));
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/licitaciones/LIC-1",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });
});

describe("plantilla de tareas", () => {
  it("descarta filas sin título y convierte el plazo", () => {
    expect(
      filasATareas(
        [
          { titulo: " Revisión legal ", dias: "10" },
          { titulo: "", dias: "3" },
          { titulo: "Precio", dias: "" },
        ],
        20,
      ),
    ).toEqual({
      tareas: [
        { titulo: "Revisión legal", dias_antes_limite: 10 },
        { titulo: "Precio", dias_antes_limite: null },
      ],
      error: null,
    });
  });

  it.each([
    ["un plazo que no es número es un error, no «sin plazo»", ["diez"], 20, /número de días/],
    ["un plazo de más de un año es un error", ["400"], 20, /365/],
    ["respeta el máximo de tareas", ["", "", ""], 2, /como mucho 2/],
  ])("%s", (_caso, dias, maximo, error) => {
    const filas = dias.map((plazo, i) => ({ titulo: `T${i}`, dias: plazo }));
    expect(filasATareas(filas, maximo).error).toMatch(error);
  });

  it("ida y vuelta entre tareas y filas", () => {
    const tareas = [
      { titulo: "A", dias_antes_limite: 5 },
      { titulo: "B", dias_antes_limite: null },
    ];
    expect(filasATareas(tareasAFilas(tareas), 20).tareas).toEqual(tareas);
  });
});
