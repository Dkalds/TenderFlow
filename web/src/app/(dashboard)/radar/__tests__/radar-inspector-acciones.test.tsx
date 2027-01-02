import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

const { alternar, rol } = vi.hoisted(() => ({ alternar: vi.fn(() => true), rol: { activo: "member" } }));
vi.mock("@/hooks/use-organization", () => ({ useRolActivo: () => rol.activo }));
vi.mock("@/hooks/use-seguimiento", () => ({
  useSeguimiento: () => ({
    ids: new Set<string>(),
    sigue: () => false,
    alternar,
    seguir: vi.fn(),
    dejar: vi.fn(),
    isLoading: false,
    enVuelo: false,
  }),
}));

import { InspectorAcciones } from "../_components/radar-inspector-acciones";
import type { Descarte } from "../_components/radar-descarte-motivo";
import type { RadarTender } from "@/hooks/use-radar";

const TENDER = { id_externo: "ES-1", titulo: "Soporte SAP", url: null } as unknown as RadarTender;

function pintar(decisiones?: Descarte["decisiones"], tender = TENDER) {
  const h = { onDismiss: vi.fn(), onAplazar: vi.fn(), onFollowed: vi.fn(), onOpenPursuit: vi.fn() };
  const [dismiss, restaurar] = [vi.fn(), vi.fn()];
  render(<InspectorAcciones tender={tender} opening={false} descarte={{ decisiones, dismiss, restaurar }} {...h} />);
  return { ...h, dismiss, restaurar };
}

type Decision = NonNullable<NonNullable<Descarte["decisiones"]>["historial"]>[number];
const decision = (extra: Partial<Decision>): Decision => ({
  id_externo: "ES-1",
  accion: null,
  autor_id: null,
  cambio: false,
  creado: "2026-12-01T10:00:00Z",
  equipo: false,
  hasta: null,
  motivo: null,
  restaurado_at: null,
  restaurado_por: null,
  revisar_si: null,
  vigente: true,
  ...extra,
});
const fuera = (extra: Partial<Decision>, puede_decidir_equipo = false) =>
  pintar({ ids: ["ES-1"], puede_decidir_equipo, historial: [decision(extra)] });

function pulsar(name: string | RegExp, recordarEn?: string) {
  const h = pintar();
  if (recordarEn) fireEvent.change(screen.getByLabelText("Recordar en"), { target: { value: recordarEn } });
  fireEvent.click(screen.getByRole("button", { name }));
  return h;
}

// Silenciar y posponer caducan: ninguno se confunde con «Descartar».
describe("InspectorAcciones", () => {
  beforeEach(() => {
    rol.activo = "member";
  });

  it("con el rol de solo lectura quedan seguir, comparar y la oportunidad que el equipo ya tenga", () => {
    rol.activo = "viewer";
    pintar(undefined, { ...TENDER, pursuit_id: 12, pursuit_status: "preparing" });
    expect(screen.getAllByRole("button").map((boton) => boton.textContent)).toEqual(["Seguir", "Comparar"]);
    expect(screen.getByRole("link", { name: "Ver oportunidad" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("CU-10: si el equipo ya tiene la oportunidad, lleva a ella en vez de volver a abrirla", () => {
    pintar(undefined, { ...TENDER, pursuit_id: 12, pursuit_status: "preparing" });
    expect(screen.getByRole("link", { name: "Ver oportunidad" })).toHaveAttribute("href", "/oportunidades/12");
    expect(screen.queryByRole("button", { name: "Abrir oportunidad" })).toBeNull();
  });

  // Con una API anterior el campo no llega: no se supone que la haya.
  it.each([undefined, null])("con pursuit_id %s se puede abrir", (pursuit_id) => {
    const h = pintar(undefined, { ...TENDER, pursuit_id });
    fireEvent.click(screen.getByRole("button", { name: "Abrir oportunidad" }));
    expect(h.onOpenPursuit).toHaveBeenCalledTimes(1);
  });

  it("silenciar pide 30 días y no descarta", () => {
    const h = pulsar(/Silenciar 30 días/);
    expect(h.onAplazar).toHaveBeenCalledWith("silenciar", 30);
    expect(h.onDismiss).not.toHaveBeenCalled();
  });

  it("posponer manda el plazo elegido", () => {
    expect(pulsar(/Posponer/, "14").onAplazar).toHaveBeenCalledWith("posponer", 14);
  });

  it("seguir pasa por el control único y avisa con el estado nuevo", () => {
    const h = pulsar("Seguir");
    expect(alternar).toHaveBeenCalledWith(["ES-1"]);
    expect(h.onFollowed).toHaveBeenCalledWith(true);
    expect(h.onAplazar).not.toHaveBeenCalled();
  });

  it("descartar sigue siendo su propio botón", () => {
    const h = pulsar("Descartar");
    expect(h.onDismiss).toHaveBeenCalledTimes(1);
    expect(h.onAplazar).not.toHaveBeenCalled();
  });

  it("descartar con motivo va aparte del descarte simple y no lo dispara", () => {
    const h = pintar({ ids: [], puede_decidir_equipo: false, historial: [] });
    fireEvent.click(screen.getByRole("button", { name: "Descartar con motivo" }));
    // Sin permiso para decidir por el equipo no se ofrece.
    expect(screen.queryByRole("checkbox")).toBeNull();
    fireEvent.change(screen.getByLabelText("Motivo (privado)"), { target: { value: " Fuera de zona " } });
    fireEvent.click(screen.getByRole("button", { name: "Descartar solo para mí" }));
    expect(h.dismiss).toHaveBeenCalledWith(TENDER, { equipo: false, motivo: "Fuera de zona", revisar_si: null });
    expect(h.onDismiss).not.toHaveBeenCalled();
  });

  it("lo pospuesto dice hasta cuándo y se restaura: no ofrece descartar ni volver a posponer", () => {
    const h = fuera({ accion: "posponer", hasta: "2027-01-20T10:00:00Z" });
    expect(screen.getByText(/^Pospuesta hasta 20/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Descartar|Silenciar|Posponer/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Restaurar" }));
    expect(h.restaurar).toHaveBeenCalledWith("ES-1", false);
  });

  it("lo que descartó el equipo lo restaura quien decide por él, y nadie más", () => {
    const h = fuera({ equipo: true }, true);
    fireEvent.click(screen.getByRole("button", { name: "Restaurar para el equipo" }));
    expect(h.restaurar).toHaveBeenCalledWith("ES-1", true);
    cleanup();
    fuera({ equipo: true });
    expect(screen.getByText("Descartada para el equipo")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Restaurar/ })).toBeNull();
  });

  it.each([
    ["sin las decisiones cargadas", undefined],
    ["con la señal ya descartada", { ids: ["ES-1"], puede_decidir_equipo: true, historial: [] }],
  ])("%s no ofrece el descarte con motivo", (_caso, decisiones) => {
    pintar(decisiones);
    expect(screen.queryByRole("button", { name: "Descartar con motivo" })).toBeNull();
  });
});
