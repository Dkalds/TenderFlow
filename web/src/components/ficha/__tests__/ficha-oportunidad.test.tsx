import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

const { push, mutateAsync, usePursuitsMock, setActiveOrganizationId, pliego, rol } = vi.hoisted(() => ({
  rol: { activo: "member" },
  push: vi.fn(),
  mutateAsync: vi.fn(),
  usePursuitsMock: vi.fn(),
  setActiveOrganizationId: vi.fn(),
  pliego: { ficha: undefined as unknown, running: false, start: vi.fn().mockResolvedValue({ running: true }) },
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));
vi.mock("@/hooks/use-tender-fact-sheet", () => ({
  useTenderFactSheet: () => ({ data: pliego.ficha, isLoading: false }),
  useTenderFactSheetExtraction: () => ({ start: pliego.start, isStarting: false, running: pliego.running }),
}));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  useRolActivo: () => rol.activo,
  useOrganizationStore: (selector: (state: { setActiveOrganizationId: typeof setActiveOrganizationId }) => unknown) =>
    selector({ setActiveOrganizationId }),
}));
vi.mock("@/hooks/use-pursuits", () => ({
  usePursuits: (filters: unknown) => usePursuitsMock(filters),
  useCreatePursuit: () => ({ mutateAsync, isPending: false }),
}));

import { ExtraerPliegoBoton, OportunidadBoton } from "@/components/ficha/ficha-oportunidad";
import { conProveedores } from "@/test/proveedores";

beforeEach(() => {
  rol.activo = "member";
});

it("con el rol de solo lectura no ofrece abrirla, pero sí ver la que haya", () => {
  rol.activo = "viewer";
  usePursuitsMock.mockReturnValue({ data: { items: [] }, isPending: false });
  render(<OportunidadBoton licitacionId="EXP-1" />);
  expect(screen.queryByRole("button")).toBeNull();

  usePursuitsMock.mockReturnValue({ data: { items: [{ id: 5 }] }, isPending: false });
  render(<OportunidadBoton licitacionId="EXP-1" />);
  expect(screen.getByRole("link", { name: "Ver oportunidad" })).toBeInTheDocument();
});

describe("OportunidadBoton", () => {
  it("si el expediente ya tiene oportunidad, lleva a ella", () => {
    usePursuitsMock.mockReturnValue({ data: { items: [{ id: 5 }] }, isPending: false });
    render(<OportunidadBoton licitacionId="EXP-1" />);

    expect(usePursuitsMock).toHaveBeenCalledWith({ licitacion_id: "EXP-1", limit: 1 });
    expect(screen.getByRole("link", { name: "Ver oportunidad" })).toHaveAttribute("href", "/oportunidades/5");
  });

  it("si no, la abre y navega a ella", async () => {
    usePursuitsMock.mockReturnValue({ data: { items: [] }, isPending: false });
    mutateAsync.mockResolvedValue({ id: 9, organization_id: 7 });
    render(<OportunidadBoton licitacionId="EXP-1" />);

    fireEvent.click(screen.getByRole("button", { name: "Abrir oportunidad" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/oportunidades/9"));
    expect(mutateAsync).toHaveBeenCalledWith({ licitacion_id: "EXP-1" });
    expect(setActiveOrganizationId).toHaveBeenCalledWith(7);
  });
});

describe("ExtraerPliegoBoton", () => {
  const montar = (ficha: unknown, running = false) => {
    Object.assign(pliego, { ficha, running });
    render(<ExtraerPliegoBoton licitacionId="EXP-1" />, { wrapper: conProveedores() });
  };

  it("sin ficha del pliego, la lanza desde la cabecera", async () => {
    montar(undefined);
    fireEvent.click(screen.getByRole("button", { name: "Extraer pliego" }));
    await waitFor(() => expect(pliego.start).toHaveBeenCalledTimes(1));
  });

  it("mientras extrae, dice que está en ello y no se puede repetir", () => {
    montar(undefined, true);
    expect(screen.getByRole("button", { name: "Extrayendo pliego…" })).toBeDisabled();
  });

  it("con la ficha ya extraída no ofrece extraerla otra vez", () => {
    montar({ status: "extracted", facts: {} });
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
