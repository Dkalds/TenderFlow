/** La pregunta con la que empieza una cuenta vacía, en el sitio del titular (CU-51). */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { marcarDescartado } from "@/components/onboarding/descarte";
import { nifDejado, olvidarNif } from "@/components/onboarding/nif-de-entrada";
import { useOrganizationStore } from "@/lib/organization-store";
import { conAmbito } from "@/test/con-ambito";
import { irA, router } from "@/test/navegacion-superficial";
import { apiDoble } from "@/test/respuesta-api";
import { ResumenView } from "../resumen-view";

const NIF = "B12345674"; // pragma: allowlist secret
const CIERRES = "GET /api/v1/analytics/calendario/vencimientos";
const ORGANIZACIONES = "GET /api/v1/organizations";
const REGLAS = "GET /api/v1/watchlist/rules";
const PURSUITS = "GET /api/v1/pursuits";
const PERSONAL = { id: 1, name: "Noa Ruiz", role: "owner", is_personal: true };

const RESPUESTAS = {
  [ORGANIZACIONES]: [200, [PERSONAL]],
  [REGLAS]: [200, { items: [] }],
  [PURSUITS]: [200, { items: [], total: 0, limit: 50, offset: 0, organization_id: 1 }],
  [CIERRES]: [
    200,
    {
      desde: "2026-12-31",
      hasta: "2027-01-29",
      total: 12,
      abiertas_despues: 63,
      dias: [{ fecha: "2027-01-08", count: 12, importe: 0 }],
      dia_pico: { fecha: "2027-01-08", count: 12, importe: 0 },
      tramo_pico: { desde: "2027-01-08", hasta: "2027-01-12", count: 12 },
      kpis: { hoy: "2026-12-31", abiertas: 183, vencen_hoy: 0, vencen_7d: 0, vencen_resto_mes: 0 },
    },
  ],
  "GET /api/v1/pursuits/agenda": [
    200,
    {
      items: [],
      kpis: {},
      contadores: { go_no_go: 0, accion_vencida: 0, plazo_semana: 0, plazo_semana_importe_eur: 0, sin_paso: 0 },
    },
  ],
  "GET /api/v1/analytics/scoring": [200, { opportunities: [], total_scored: 400 }],
  "GET /api/v1/pursuits/metrics": [200, { oportunidades_por_estado: [], pipeline_value_eur: 0 }],
  "GET /api/v1/analytics/resumen/novedades": [200, { count: 0, sample: [], desde: "2026-12-29T08:15:00+00:00" }],
  "GET /api/v1/licitaciones/cursor": [200, { items: [] }],
} satisfies Record<string, [number, unknown]>;

const montar = (cambios: Record<string, [number, unknown]> = {}) => {
  irA("/resumen");
  const api = apiDoble({ ...RESPUESTAS, ...cambios });
  render(<ResumenView />, { wrapper: conAmbito("") });
  return api;
};
const pregunta = () =>
  screen.findByRole("heading", { level: 1, name: (nombre) => nombre.endsWith("¿Cuál es el NIF de tu empresa?") });
const primerosPasos = () => screen.queryByRole("region", { name: "Primeros pasos" });
const pulsar = (name: string) => {
  const boton = screen.getByRole("button", { name });
  boton.focus();
  fireEvent.click(boton);
};

beforeEach(() => {
  window.localStorage.clear();
  olvidarNif();
  useOrganizationStore.setState({ activeOrganizationId: null, ultimaPorDefecto: undefined });
});

it("a una cuenta vacía le pregunta el NIF y nada más, con los cierres detrás", async () => {
  montar();
  await pregunta();
  expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  expect(primerosPasos()).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /Agenda/ })).not.toBeInTheDocument();
  expect(await screen.findByRole("link", { name: /63 cierran.*después/ })).toBeInTheDocument();
});

describe("«Buscar»", () => {
  it("lleva a Equipo con el NIF, que no va en la dirección", async () => {
    montar();
    await pregunta();
    fireEvent.change(screen.getByLabelText("NIF"), { target: { value: " b-12.345.674 " } });
    pulsar("Buscar");
    expect(router.push).toHaveBeenCalledExactlyOnceWith("/equipo?tab=organizacion");
    expect(nifDejado()).toBe(NIF);
  });

  it("con uno que no cuadra lo dice ahí, y no sale de Resumen", async () => {
    montar();
    await pregunta();
    const campo = screen.getByLabelText("NIF");
    fireEvent.change(campo, { target: { value: "B12345675" } });
    pulsar("Buscar");
    expect(campo).toHaveAccessibleDescription(/Ese NIF no cuadra/);
    expect(campo).toBeInvalid();
    expect(router.push).not.toHaveBeenCalled();
    expect(nifDejado()).toBeNull();

    fireEvent.change(campo, { target: { value: NIF } });
    expect(campo).toBeValid();
  });

  it("sin haber escrito nada, pide el NIF en vez de decir que no cuadra", async () => {
    montar();
    await pregunta();
    pulsar("Buscar");
    expect(screen.getByLabelText("NIF")).toHaveAccessibleDescription("Escribe el NIF de tu empresa.");
    expect(router.push).not.toHaveBeenCalled();
  });
});

it("«Ahora no» deja los primeros pasos, no vuelve a preguntar y el foco sigue en la pantalla", async () => {
  montar();
  await pregunta();
  pulsar("Ahora no");
  await waitFor(() => expect(primerosPasos()).toBeInTheDocument());
  expect(screen.getByRole("heading", { level: 1 })).not.toHaveTextContent("NIF");
  expect(document.activeElement).toContainElement(screen.getByRole("heading", { level: 1 }));
  expect(window.localStorage.getItem("lsap:v1:onboarding-nif-oculto")).toBe("true");
});

it("si los cierres no cargan, lo que se ve es el fallo y cómo reintentar", async () => {
  montar({ [CIERRES]: [500, { detail: "fallo" }] });
  expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo cargar.");
  expect(screen.queryByLabelText("NIF")).not.toBeInTheDocument();
});

it("a quien ya ocultó los primeros pasos no le pregunta", async () => {
  marcarDescartado();
  montar();
  expect(await screen.findByRole("link", { name: /63 cierran.*después/ })).toBeInTheDocument();
  expect(screen.queryByLabelText("NIF")).not.toBeInTheDocument();
});
