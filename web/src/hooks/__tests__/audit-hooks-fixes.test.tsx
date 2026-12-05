/**
 * Regresiones fijadas tras la auditoría de hooks y utilidades (`hooks/` y `lib/`):
 *
 * 1. `useAsignarKitItem` invalida tareas, detalle, agenda y listado (tablero).
 * 2. `competitiveKeys.partners` (socios UTE) discrimina por `limite`.
 * 3. `useMarco` fija `staleTime: 0` explícito frente al default global de 5 min,
 *    y `useLicitacion` propaga `signal`.
 * 4. Las mutaciones de comentarios, tareas y oportunidades acotan sus
 *    invalidaciones sin tirar `adjuntosPolitica` ni `organizationKeys.all`.
 * 5. `consumeStream` cancela el lector SSE al recibir `[DONE]` y corta ante
 *    líneas que superan `MAX_SSE_LINE_LENGTH`.
 */
import * as React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, renderHook, waitFor } from "@testing-library/react";

import { useOrganizationStore } from "@/hooks/use-organization";
import { useAsignarKitItem } from "@/hooks/use-pursuit-kit";
import { useLicitacion, useMarco } from "@/hooks/use-licitacion";
import { useSociosUte } from "@/hooks/use-empresa-competencia";
import { useAddPursuitComment } from "@/hooks/use-pursuit-comments";
import { useActualizarTarea, useCrearTarea } from "@/hooks/use-pursuit-tasks";
import { useUpdatePursuit } from "@/hooks/use-pursuits";
import { consumeStream, MAX_SSE_LINE_LENGTH } from "@/lib/ask-stream";
import {
  competitiveKeys,
  licitacionKeys,
  organizationKeys,
  pursuitCommentKeys,
  pursuitKeys,
} from "@/lib/query-keys";
import { callUrl, jsonResponse } from "./fetch-call";

vi.mock("@/lib/analytics", () => ({
  registrarEvento: vi.fn(),
  primeraVez: vi.fn(() => "si"),
  tramoDeItems: vi.fn(() => "1-5"),
}));

const ORG = {
  id: 7,
  name: "Equipo",
  is_personal: false,
  role: "owner",
  created_at: "2026-09-18T00:00:00Z",
} as const;

function crearClienteYWrapper(staleTime = 0) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime } },
  });
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, wrapper };
}

function stubApi(responder: (url: string) => unknown) {
  const fetchMock = vi.fn().mockImplementation((...call: unknown[]) => {
    const url = callUrl(call);
    return Promise.resolve(
      jsonResponse(url.startsWith("/api/v1/organizations") ? [ORG] : responder(url)),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("useAsignarKitItem", () => {
  it("invalida tareas, detalle, agenda, listado, carga y actividad al asignar un documento", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 7 });
    const kitAsignado = {
      licitacion_id: "L1",
      sin_extraccion: false,
      estado_ficha: "extraida",
      items: [
        {
          clave: "1:garantia",
          nombre: "Garantía",
          sobre: "sobre_a",
          listo: false,
          tarea_id: 50,
          responsable_user_id: 42,
          responsable_name: "Ana",
        },
      ],
    };
    stubApi(() => kitAsignado);
    const { client, wrapper } = crearClienteYWrapper();

    const claveTareas = [...pursuitKeys.tasks(3), 7];
    const claveOtrasTareas = [...pursuitKeys.tasks(99), 7];
    const claveDetalle = [...pursuitKeys.detail("3"), 7];
    const claveAgenda = [...pursuitKeys.agenda, { soloMios: false, tecnologia: null, ccaa: null }, 7];
    const claveListaVacia = [...pursuitKeys.list({}), 7];
    const claveListaFiltrada = [...pursuitKeys.list({ status: "preparing" }), 7];
    const claveCarga = pursuitKeys.direccionCarga(7);
    const claveActividad = pursuitKeys.actividad(7, null);

    client.setQueryData(claveTareas, []);
    client.setQueryData(claveOtrasTareas, []);
    client.setQueryData(claveDetalle, { id: 3 });
    client.setQueryData(claveAgenda, { items: [] });
    client.setQueryData(claveListaVacia, { items: [], total: 0 });
    client.setQueryData(claveListaFiltrada, { items: [], total: 0 });
    client.setQueryData(claveCarga, { usuarios: [] });
    client.setQueryData(claveActividad, { items: [] });
    client.setQueryData(pursuitKeys.adjuntosPolitica, { habilitado: true });

    const { result } = renderHook(() => useAsignarKitItem(3), { wrapper });
    await waitFor(() => expect(useOrganizationStore.getState().activeOrganizationId).toBe(7));
    await result.current.mutateAsync({ clave: "1:garantia", responsable_user_id: 42 });

    expect(client.getQueryState(claveTareas)?.isInvalidated).toBe(true);
    expect(client.getQueryState(claveDetalle)?.isInvalidated).toBe(true);
    expect(client.getQueryState(claveAgenda)?.isInvalidated).toBe(true);
    expect(client.getQueryState(claveListaVacia)?.isInvalidated).toBe(true);
    expect(client.getQueryState(claveListaFiltrada)?.isInvalidated).toBe(true);
    expect(client.getQueryState(claveCarga)?.isInvalidated).toBe(true);
    expect(client.getQueryState(claveActividad)?.isInvalidated).toBe(true);
    // No invalida recursos sin relación.
    expect(client.getQueryState(claveOtrasTareas)?.isInvalidated).toBe(false);
    expect(client.getQueryState(pursuitKeys.adjuntosPolitica)?.isInvalidated).toBe(false);
  });
});

describe("sociosUte (competitiveKeys.partners)", () => {
  it("produce claves distintas para distinto límite", () => {
    const clave5 = competitiveKeys.partners("7221", "Madrid", 5);
    const clave10 = competitiveKeys.partners("7221", "Madrid", 10);

    expect(clave5).not.toEqual(clave10);
    expect(clave5).toEqual(competitiveKeys.partners("7221", "Madrid", 5));
  });

  it("evita colisiones en caché cuando useSociosUte cambia de límite", async () => {
    const fetchMock = stubApi(() => ({ socios: [], lideres: [] }));
    const { client, wrapper } = crearClienteYWrapper(5 * 60 * 1000);

    const primero = renderHook(() => useSociosUte("7221", "Madrid", 5), { wrapper });
    await waitFor(() => expect(primero.result.current.isSuccess).toBe(true));

    const segundo = renderHook(() => useSociosUte("7221", "Madrid", 10), { wrapper });
    await waitFor(() => expect(segundo.result.current.isSuccess).toBe(true));

    expect(client.getQueryData(competitiveKeys.partners("7221", "Madrid", 5))).toBeDefined();
    expect(client.getQueryData(competitiveKeys.partners("7221", "Madrid", 10))).toBeDefined();
    const llamadas = fetchMock.mock.calls.map(callUrl).filter((u) => u.includes("/competitive/partners"));
    expect(llamadas).toHaveLength(2);
  });
});

describe("useMarco y useLicitacion", () => {
  it("useMarco configura staleTime: 0 explícito aunque el QueryClient global tenga 5 min", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 7 });
    stubApi(() => ({ tipo: "acuerdo_marco", admitidos: [] }));
    const { client, wrapper } = crearClienteYWrapper(5 * 60 * 1000);

    const { result } = renderHook(() => useMarco("LIC-1"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const query = client.getQueryCache().find({
      queryKey: [...licitacionKeys.marco("LIC-1"), 7],
      exact: true,
    });
    expect(query).toBeDefined();
    expect(query?.isStale()).toBe(true);
    const observerOptions = query?.observers[0]?.options as { staleTime?: number } | undefined;
    expect(observerOptions?.staleTime).toBe(0);
  });

  it("useLicitacion propaga signal a fetch", async () => {
    const fetchMock = stubApi(() => ({ id_externo: "LIC-1", titulo: "Contrato" }));
    const { wrapper } = crearClienteYWrapper();

    const { result } = renderHook(() => useLicitacion("LIC-1"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    const llamada = fetchMock.mock.calls.find((c) => callUrl(c).includes("/api/v1/licitaciones/LIC-1"));
    expect(llamada).toBeDefined();
    const init = llamada?.[1] as RequestInit | undefined;
    expect(init?.signal).toBeInstanceOf(AbortSignal);
  });
});

describe("invalidaciones acotadas en comentarios, tareas y oportunidades", () => {
  it("añadir un comentario invalida hilo, detalle y listado sin tocar política de adjuntos ni otras oportunidades", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 7 });
    stubApi(() => ({ id: 10, pursuit_id: 3, body: "nota" }));
    const { client, wrapper } = crearClienteYWrapper();

    const hilo = [...pursuitCommentKeys.thread(3), 7];
    const detalle = [...pursuitKeys.detail("3"), 7];
    const otroDetalle = [...pursuitKeys.detail("8"), 7];
    const listado = [...pursuitKeys.list({}), 7];

    client.setQueryData(hilo, { items: [], total: 0 });
    client.setQueryData(detalle, { id: 3 });
    client.setQueryData(otroDetalle, { id: 8 });
    client.setQueryData(listado, { items: [], total: 0 });
    client.setQueryData(pursuitKeys.adjuntosPolitica, { habilitado: true });

    const { result } = renderHook(() => useAddPursuitComment(3), { wrapper });
    await result.current.mutateAsync({ body: "nota", idempotencyKey: "k-1" });

    expect(client.getQueryState(hilo)?.isInvalidated).toBe(true);
    expect(client.getQueryState(detalle)?.isInvalidated).toBe(true);
    expect(client.getQueryState(listado)?.isInvalidated).toBe(true);
    expect(client.getQueryState(otroDetalle)?.isInvalidated).toBe(false);
    expect(client.getQueryState(pursuitKeys.adjuntosPolitica)?.isInvalidated).toBe(false);
  });

  it("crear o actualizar una tarea invalida tareas, kit, detalle, listado, agenda y carga sin tocar organizaciones ni política", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 7 });
    stubApi(() => ({ id: 99, pursuit_id: 3, titulo: "Revisar pliego", estado: "hecha" }));
    const { client, wrapper } = crearClienteYWrapper();

    const tareas = [...pursuitKeys.tasks(3), 7];
    const otrasTareas = [...pursuitKeys.tasks(8), 7];
    const kit = pursuitKeys.kit(3, 7);
    const otroKit = pursuitKeys.kit(8, 7);
    const detalle = [...pursuitKeys.detail("3"), 7];
    const listado = [...pursuitKeys.list({}), 7];
    const agenda = [...pursuitKeys.agenda, {}, 7];
    const carga = pursuitKeys.direccionCarga(7);

    const sembrar = () => {
      client.setQueryData(tareas, []);
      client.setQueryData(otrasTareas, []);
      client.setQueryData(kit, { items: [] });
      client.setQueryData(otroKit, { items: [] });
      client.setQueryData(detalle, { id: 3 });
      client.setQueryData(listado, { items: [], total: 0 });
      client.setQueryData(agenda, { items: [] });
      client.setQueryData(carga, { usuarios: [] });
      client.setQueryData(pursuitKeys.adjuntosPolitica, { habilitado: true });
      client.setQueryData(organizationKeys.all, [ORG]);
    };

    sembrar();
    const crear = renderHook(() => useCrearTarea(), { wrapper });
    await crear.result.current.mutateAsync({ pursuitId: 3, titulo: "Revisar pliego" });

    for (const clave of [tareas, kit, detalle, listado, agenda, carga]) {
      expect(client.getQueryState(clave)?.isInvalidated).toBe(true);
    }
    for (const clave of [otrasTareas, otroKit, pursuitKeys.adjuntosPolitica, organizationKeys.all]) {
      expect(client.getQueryState(clave)?.isInvalidated).toBe(false);
    }

    sembrar();
    const actualizar = renderHook(() => useActualizarTarea(), { wrapper });
    await actualizar.result.current.mutateAsync({ pursuitId: 3, taskId: 99, estado: "hecha" });

    for (const clave of [tareas, kit, detalle, listado, agenda, carga]) {
      expect(client.getQueryState(clave)?.isInvalidated).toBe(true);
    }
    for (const clave of [otrasTareas, otroKit, pursuitKeys.adjuntosPolitica, organizationKeys.all]) {
      expect(client.getQueryState(clave)?.isInvalidated).toBe(false);
    }
  });

  it("actualizar una oportunidad invalida sus dependencias reales sin tocar organizaciones ni política", async () => {
    useOrganizationStore.setState({ activeOrganizationId: 7 });
    stubApi(() => ({ id: 3, status: "won", version: 2 }));
    const { client, wrapper } = crearClienteYWrapper();

    const listado = [...pursuitKeys.list({}), 7];
    const detalle = [...pursuitKeys.detail("3"), 7];
    const otroDetalle = [...pursuitKeys.detail("8"), 7];
    const agenda = [...pursuitKeys.agenda, {}, 7];
    const metricas = [...pursuitKeys.metrics, 7];
    const cartera = pursuitKeys.cartera(7);

    client.setQueryData(listado, { items: [], total: 0 });
    client.setQueryData(detalle, { id: 3, version: 1 });
    client.setQueryData(otroDetalle, { id: 8, version: 1 });
    client.setQueryData(agenda, { items: [] });
    client.setQueryData(metricas, {});
    client.setQueryData(cartera, []);
    client.setQueryData(pursuitKeys.adjuntosPolitica, { habilitado: true });
    client.setQueryData(organizationKeys.all, [ORG]);

    const { result } = renderHook(() => useUpdatePursuit(3), { wrapper });
    await result.current.mutateAsync({ status: "won" });

    expect(client.getQueryState(listado)?.isInvalidated).toBe(true);
    expect(client.getQueryState(detalle)?.isInvalidated).toBe(true);
    expect(client.getQueryState(agenda)?.isInvalidated).toBe(true);
    expect(client.getQueryState(metricas)?.isInvalidated).toBe(true);
    expect(client.getQueryState(cartera)?.isInvalidated).toBe(true);
    expect(client.getQueryState(otroDetalle)?.isInvalidated).toBe(false);
    expect(client.getQueryState(pursuitKeys.adjuntosPolitica)?.isInvalidated).toBe(false);
    expect(client.getQueryState(organizationKeys.all)?.isInvalidated).toBe(false);
  });
});

describe("consumeStream (ask-stream.ts)", () => {
  it("cancela explícitamente el lector al recibir [DONE] en un stream aún abierto", async () => {
    const encoder = new TextEncoder();
    const onCancel = vi.fn();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"text": "Hola"}\n\ndata: [DONE]\n\n'));
        // Deliberadamente sin `controller.close()`: simula una conexión SSE
        // que sigue abierta tras el marcador de fin.
      },
      cancel: onCancel,
    });
    const res = new Response(body, {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    });

    const tokens: string[] = [];
    const result = await consumeStream(res, { onToken: (acc) => tokens.push(acc) });

    expect(result.answer).toBe("Hola");
    expect(tokens).toEqual(["Hola"]);
    await waitFor(() => expect(onCancel).toHaveBeenCalledTimes(1));
  });

  it("aborta con error claro y cancela el lector cuando una línea sin salto desborda el tope", async () => {
    const encoder = new TextEncoder();
    const onCancel = vi.fn();
    const mitad = Math.ceil((MAX_SSE_LINE_LENGTH + 16) / 2);
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode("data: " + "a".repeat(mitad)));
        controller.enqueue(encoder.encode("a".repeat(mitad)));
      },
      cancel: onCancel,
    });
    const res = new Response(body, {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    });

    await expect(consumeStream(res, { onToken: vi.fn() })).rejects.toThrow(
      /tamaño máximo/i,
    );
    await waitFor(() => expect(onCancel).toHaveBeenCalledTimes(1));
  });

  it("aborta también cuando una única línea terminada en salto supera el tope", async () => {
    const encoder = new TextEncoder();
    const onCancel = vi.fn();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(`data: ${"b".repeat(MAX_SSE_LINE_LENGTH + 1)}\n`));
      },
      cancel: onCancel,
    });
    const res = new Response(body, {
      status: 200,
      headers: { "content-type": "text/event-stream" },
    });

    await expect(consumeStream(res, { onToken: vi.fn() })).rejects.toThrow(
      /tamaño máximo/i,
    );
    await waitFor(() => expect(onCancel).toHaveBeenCalledTimes(1));
  });
});
