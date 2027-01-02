/**
 * CU-04 — triaje desde el resumen diario: el correo abre la ficha con la
 * intención en la URL y la franja la ofrece; nada se escribe hasta pulsar un botón.
 */
import { beforeEach, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { router } from "@/test/navegacion-superficial";
import { intencionDeTriaje, type IntencionTriaje } from "../_lib/triaje-resumen";
import { TriajeResumen } from "../_components/triaje-resumen";

const h = vi.hoisted(() => ({
  toast: vi.fn(),
  activarOrganizacion: vi.fn(),
  descartar: vi.fn(),
  recuperar: vi.fn(),
  crear: vi.fn(),
  fetchWithAuth: vi.fn(),
  puedeEscribir: true,
}));

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/toast", () => ({ toast: Object.assign(h.toast, { success: vi.fn() }) }));
vi.mock("@/hooks/use-organization", () => ({
  useOrganizationStore: (selector: (s: unknown) => unknown) =>
    selector({ setActiveOrganizationId: h.activarOrganizacion }),
  useActiveOrganizationId: () => 7,
  organizacionResuelta: (id: unknown) => id !== undefined,
  usePuedeEscribir: () => h.puedeEscribir,
}));
vi.mock("@/hooks/use-radar", () => ({
  useDismissRadarTender: () => ({ mutate: h.descartar, isPending: false }),
  useRestoreRadarTender: () => ({ mutate: h.recuperar }),
}));
vi.mock("@/hooks/use-pursuits", () => ({ useCreatePursuit: () => ({ mutateAsync: h.crear, isPending: false }) }));
vi.mock("@/lib/api-client", () => ({ fetchWithAuth: h.fetchWithAuth }));

const DESGLOSE = { afinidad: 30, importe: 12 };

function montar(intencion: IntencionTriaje) {
  const onCerrar = vi.fn();
  render(<TriajeResumen idExterno="EXP-1" intencion={intencion} onCerrar={onCerrar} />, { wrapper: conProveedores() });
  return onCerrar;
}

/** Espera a que la puntuación pedida por id haya llegado al componente. */
async function conPuntuacion() {
  await waitFor(() => expect(h.fetchWithAuth).toHaveBeenCalled());
  await new Promise((resolver) => setTimeout(resolver, 0));
}

const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => {
  h.puedeEscribir = true;
  h.crear.mockResolvedValue({ id: 42, organization_id: 3 });
  h.fetchWithAuth.mockResolvedValue({
    opportunities: [{ id_externo: "EXP-1", score: 81, band: "Caliente", desglose: DESGLOSE }],
  });
});

it.each([
  ["resumen", "interesa", "interesa"],
  ["resumen", "descartar", "descartar"],
  ["resumen", "otra", null],
  ["resumen", null, null],
  ["radar", "interesa", null],
  [null, "interesa", null],
])("intencionDeTriaje(%s, %s) es %s", (origen, intencion, esperada) => {
  expect(intencionDeTriaje(origen, intencion)).toBe(esperada);
});

it("no escribe nada al montarse: la acción la confirma un botón", async () => {
  montar("interesa");
  expect(screen.getByText("Desde tu resumen diario")).toBeInTheDocument();
  await conPuntuacion();
  expect(String(h.fetchWithAuth.mock.calls[0][0])).toBe("/api/v1/analytics/scoring?ids=EXP-1&organization_id=7");
  expect(h.crear).not.toHaveBeenCalled();
  expect(h.descartar).not.toHaveBeenCalled();
});

it("con el rol de solo lectura no sale: no hay nada que pueda decidir", () => {
  h.puedeEscribir = false;
  montar("interesa");
  expect(screen.queryByText("Desde tu resumen diario")).toBeNull();
});

it("«Abrir oportunidad» sella score, banda y desglose, y lleva a la oportunidad", async () => {
  montar("interesa");
  await conPuntuacion();
  pulsar("Abrir oportunidad");
  await waitFor(() => expect(router.push).toHaveBeenCalledWith("/oportunidades/42"));
  expect(h.crear).toHaveBeenCalledWith({
    licitacion_id: "EXP-1",
    score_al_abrir: 81,
    banda_al_abrir: "Caliente",
    desglose_al_abrir: DESGLOSE,
  });
  expect(h.activarOrganizacion).toHaveBeenCalledWith(3);
});

it("sin puntuación para esa licitación no sella nada inventado", async () => {
  h.fetchWithAuth.mockResolvedValue({ opportunities: [] });
  montar("interesa");
  await conPuntuacion();
  pulsar("Abrir oportunidad");
  await waitFor(() => expect(h.crear).toHaveBeenCalled());
  expect(h.crear).toHaveBeenCalledWith({
    licitacion_id: "EXP-1",
    score_al_abrir: null,
    banda_al_abrir: null,
    desglose_al_abrir: null,
  });
});

it("«Descartar» descarta la señal con su puntuación, cierra la franja y deja deshacer", async () => {
  const onCerrar = montar("descartar");
  await conPuntuacion();
  pulsar("Descartar");
  expect(h.descartar).toHaveBeenCalledTimes(1);
  const [descarte, opciones] = h.descartar.mock.calls[0] as [unknown, { onSuccess: () => void }];
  expect(descarte).toEqual({ idExterno: "EXP-1", score: 81, banda: "Caliente", desglose: DESGLOSE });
  opciones.onSuccess();
  expect(onCerrar).toHaveBeenCalled();
  const aviso = h.toast.mock.calls[0][1] as { action: { onClick: () => void } };
  aviso.action.onClick();
  expect(h.recuperar).toHaveBeenCalledWith("EXP-1");
});

it("«Ahora no» quita la franja sin decidir nada", () => {
  const onCerrar = montar("descartar");
  pulsar("Ahora no");
  expect(onCerrar).toHaveBeenCalled();
  expect(h.descartar).not.toHaveBeenCalled();
  expect(h.crear).not.toHaveBeenCalled();
});
