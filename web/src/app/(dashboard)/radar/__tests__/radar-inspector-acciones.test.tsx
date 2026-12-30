import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const { alternar } = vi.hoisted(() => ({ alternar: vi.fn(() => true) }));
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
import type { RadarTender } from "@/hooks/use-radar";

const TENDER = { id_externo: "ES-1", titulo: "Soporte SAP", url: null } as unknown as RadarTender;

function pulsar(name: string | RegExp, recordarEn?: string) {
  const h = { onDismiss: vi.fn(), onAplazar: vi.fn(), onFollowed: vi.fn(), onOpenPursuit: vi.fn() };
  render(<InspectorAcciones tender={TENDER} opening={false} {...h} />);
  if (recordarEn) fireEvent.change(screen.getByLabelText("Recordar en"), { target: { value: recordarEn } });
  fireEvent.click(screen.getByRole("button", { name }));
  return h;
}

// Silenciar y posponer caducan: ninguno se confunde con «Descartar».
describe("InspectorAcciones", () => {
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
});
