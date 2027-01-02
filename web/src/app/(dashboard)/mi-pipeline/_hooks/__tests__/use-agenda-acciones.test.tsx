import { describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import type { PipelineAgenda } from "@/hooks/use-pursuits";

/** A qué mutación llama cada gesto de una fila y adónde lleva, sin pintar la agenda. */

const {
  toast,
  setActiveOrganizationId,
  dismissMutate,
  restoreMutate,
  createPursuit,
  moverMutate,
  crearTarea,
  actualizarTarea,
  fijarFechaFin,
} = vi.hoisted(() => {
  const conExito = () => vi.fn((_vars?: unknown, opts?: { onSuccess?: () => void }) => opts?.onSuccess?.());
  return {
    toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }),
    setActiveOrganizationId: vi.fn(),
    dismissMutate: conExito(),
    restoreMutate: vi.fn(),
    createPursuit: vi.fn(),
    moverMutate: vi.fn(),
    crearTarea: vi.fn(),
    actualizarTarea: conExito(),
    fijarFechaFin: vi.fn(),
  };
});

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast }));
const rol = vi.hoisted(() => ({ activo: "member" }));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (s: unknown) => unknown) => selector({ setActiveOrganizationId }),
  useRolActivo: () => rol.activo,
}));
vi.mock("@/hooks/use-radar", () => ({
  useDismissRadarTender: () => ({ mutate: dismissMutate }),
  useRestoreRadarTender: () => ({ mutate: restoreMutate }),
}));
vi.mock("@/hooks/use-pursuits", () => ({
  useCreatePursuit: () => ({ mutateAsync: createPursuit, isPending: false }),
  useMoverPursuit: () => ({ mutate: moverMutate, mutateAsync: vi.fn(), isPending: false }),
}));
vi.mock("@/hooks/use-pursuit-tasks", () => ({
  useCrearTarea: () => ({ mutate: crearTarea, isPending: false }),
  useActualizarTarea: () => ({ mutate: actualizarTarea, isPending: false }),
}));
vi.mock("@/hooks/use-cartera", () => ({
  useFijarFechaFin: () => ({ mutate: fijarFechaFin, isPending: false }),
}));
vi.mock("../use-agenda-retirada", () => ({ useAgendaRetirada: () => ({}) }));

import { router } from "@/test/navegacion-superficial";
import { useAgendaAcciones } from "../use-agenda-acciones";

type AgendaItem = NonNullable<PipelineAgenda["items"]>[number];

const item = (overrides: Partial<AgendaItem>) =>
  ({ kind: "pursuit", licitacion_id: "EXP-1", pursuit_id: 11, version: 2, ...overrides }) as AgendaItem;
const SENAL = item({ kind: "senal", pursuit_id: null, licitacion_id: "SEN-1" });

const montar = () => renderHook(() => useAgendaAcciones()).result;

/** Pulsa «Deshacer» en el último aviso. */
const deshacer = (aviso: typeof toast | typeof toast.success) =>
  (aviso.mock.calls[0][1] as { action: { onClick: () => void } }).action.onClick();

describe("useAgendaAcciones", () => {
  it("seguir una señal crea la oportunidad, activa su organización y lleva a su ficha", async () => {
    createPursuit.mockResolvedValue({ id: 42, organization_id: 3 });
    const result = montar();

    await act(async () => result.current.seguir(SENAL));

    expect(createPursuit).toHaveBeenCalledWith({ licitacion_id: "SEN-1" });
    expect(setActiveOrganizationId).toHaveBeenCalledWith(3);
    expect(router.push).toHaveBeenCalledWith("/oportunidades/42");
    expect(toast.success).toHaveBeenCalledWith("Oportunidad abierta");
  });

  it("abrir una señal enseña su ficha sin crear la oportunidad", () => {
    const result = montar();

    act(() => result.current.abrir(SENAL));

    expect(new URLSearchParams(window.location.search).get("ver")).toBe("SEN-1");
    expect(createPursuit).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });

  it.each([
    ["triaje", "/radar?alertas=1"],
    ["compromisos", "/radar"],
  ] as const)("desde el carril %s el Radar se abre en %s", (carril, destino) => {
    const result = montar();
    act(() => result.current.irAlRadar(carril));
    expect(router.push).toHaveBeenCalledWith(destino);
  });

  it("si abrir la oportunidad falla, no navega ni cambia de organización", async () => {
    createPursuit.mockRejectedValue(new Error("409"));
    const result = montar();

    await act(async () => result.current.seguir(SENAL));

    expect(router.push).not.toHaveBeenCalled();
    expect(setActiveOrganizationId).not.toHaveBeenCalled();
  });

  it.each([
    ["la oportunidad de la fila", item({ kind: "tarea" }), "/oportunidades/11"],
    [
      "la renovación de un contrato",
      item({ kind: "contrato", pursuit_id: 5, renovacion_pursuit_id: 77 }),
      "/oportunidades/77",
    ],
  ])("abrir lleva a %s", (_caso, fila, destino) => {
    const result = montar();
    act(() => result.current.abrir(fila));
    expect(router.push).toHaveBeenCalledWith(destino);
    expect(createPursuit).not.toHaveBeenCalled();
  });

  it("abrir una renovación sin oportunidad la anticipa; con el rol de solo lectura enseña su ficha", async () => {
    createPursuit.mockResolvedValue({ id: 42, organization_id: 3 });
    const renovacion = item({ kind: "renovacion", pursuit_id: null, licitacion_id: "REN-1" });

    const escribe = montar();
    await act(async () => escribe.current.abrir(renovacion));
    expect(createPursuit).toHaveBeenCalledTimes(1);

    rol.activo = "viewer";
    const lee = montar();
    rol.activo = "member";
    await act(async () => lee.current.abrir(renovacion));
    expect(createPursuit).toHaveBeenCalledTimes(1);
    expect(new URLSearchParams(window.location.search).get("ver")).toBe("REN-1");
  });

  it("completar la tarea la marca hecha, y el aviso la deshace a pendiente", () => {
    const result = montar();

    act(() => result.current.completarTarea(item({ kind: "tarea", tarea_id: 4 })));
    expect(actualizarTarea).toHaveBeenCalledWith({ pursuitId: 11, taskId: 4, estado: "hecha" }, expect.any(Object));

    deshacer(toast.success);
    expect(actualizarTarea).toHaveBeenLastCalledWith({ pursuitId: 11, taskId: 4, estado: "pendiente" });
  });

  it("una fila sin los ids que pide la acción no escribe nada", () => {
    const result = montar();

    act(() => {
      result.current.completarTarea(item({ kind: "tarea", tarea_id: null }));
      result.current.decidir(item({ version: null }), { decision: "go" } as never);
      result.current.apuntarAccion(item({ pursuit_id: null }), { titulo: "Llamar", vence: null });
      result.current.fijarFechaFin(item({ kind: "contrato", cartera_id: null }), "2027-01-01");
    });

    for (const mutacion of [actualizarTarea, moverMutate, crearTarea, fijarFechaFin]) {
      expect(mutacion).not.toHaveBeenCalled();
    }
  });

  it("posponer ofrece deshacer, que restaura la señal", () => {
    const result = montar();

    act(() => result.current.posponer(SENAL));
    expect(dismissMutate).toHaveBeenCalledWith(
      expect.objectContaining({ idExterno: "SEN-1", accion: "posponer", dias: expect.any(Number) }),
      expect.any(Object),
    );

    deshacer(toast);
    expect(restoreMutate).toHaveBeenCalledWith("SEN-1");
  });
});
