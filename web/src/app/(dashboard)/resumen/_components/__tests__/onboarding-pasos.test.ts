import { describe, it, expect } from "vitest";
import {
  debeMostrarse,
  derivarPasos,
  estadoDe,
  etiquetaProgreso,
  progresoDe,
  progresoParaTelemetria,
  PASOS,
  type SenalPaso,
} from "@/components/onboarding/pasos";
import { faltaCapacidad, hayNif, hayRegla, tienePursuits } from "@/components/onboarding/senales";
import { senalCapacidad } from "@/hooks/use-estado-onboarding";
import type { Schemas, WatchlistRuleOut } from "@/lib/api-types";
import { findConsoleSpace } from "@/lib/console-spaces";

// La regla que protegen: cargando o fallido no es «te falta».

const senales = (capacidad: SenalPaso, alerta: SenalPaso, pursuit: SenalPaso) =>
  derivarPasos({ capacidad, alerta, pursuit });

it.each([
  [true, "hecho"],
  [false, "pendiente"],
  ["cargando", "cargando"],
  ["error", "desconocido"],
  [undefined, "desconocido"],
] as const)("estadoDe(%s) es «%s»", (senal, estado) => {
  expect(estadoDe(senal)).toBe(estado);
});

it.each([
  ["con todo hecho no existe", senales(true, true, true), false],
  ["mientras se comprueba tampoco", senales("cargando", "cargando", "cargando"), false],
  ["una API rota no la inventa", senales("error", "error", "error"), false],
  ["basta un pendiente acreditado", senales(true, false, "cargando"), true],
])("la banda: %s", (_caso, pasos, visible) => {
  expect(debeMostrarse(pasos)).toBe(visible);
});

describe("progreso", () => {
  it("no cuenta como hecho lo que no ha resuelto", () => {
    const progreso = progresoDe(senales(true, false, "cargando"));
    expect(progreso).toEqual({ hechos: 1, total: PASOS.length, sinResolver: 1 });
    expect(progresoParaTelemetria(progresoDe(senales(true, "error", false)))).toBe("1");
  });

  it("declara lo que falta por comprobar en vez de dar un total limpio", () => {
    expect(etiquetaProgreso({ hechos: 1, total: 3, sinResolver: 1 })).toBe("1 de 3 hechos · 1 sin comprobar");
    expect(etiquetaProgreso({ hechos: 2, total: 3, sinResolver: 0 })).toBe("2 de 3 hechos");
  });

  // Dimensión cerrada: un cuarto paso no abriría la cardinalidad de la métrica.
  it.each([
    [0, 3, "0"],
    [1, 3, "1"],
    [2, 3, "2"],
    [3, 4, "2"],
  ])("%i de %i viaja en telemetría como la categoría «%s»", (hechos, total, categoria) => {
    expect(progresoParaTelemetria({ hechos, total, sinResolver: 0 })).toBe(categoria);
  });
});

it.each<[Schemas["OrganizationCapabilitiesOut"]["campos_incompletos"], boolean]>([
  [["certificaciones", "facturacion", "referencias", "perfiles_equipo"], true],
  [["facturacion"], true],
  [["certificaciones"], true],
  [["referencias", "perfiles_equipo"], false], // el paso no los exige
  [[], false],
])("con %j incompletos, faltaCapacidad es %s", (campos_incompletos, falta) => {
  expect(faltaCapacidad({ organization_id: 1, campos_incompletos })).toBe(falta);
});

it.each<[string, SenalPaso, SenalPaso, SenalPaso]>([
  ["lo que falta del perfil basta, sin esperar al NIF", false, "cargando", false],
  ["lo que falta del perfil basta, aunque falle el NIF", false, "error", false],
  ["«hecho» exige perfil completo y NIF", true, true, true],
  ["sin NIF no está hecho", true, false, false],
  ["sin poder leer el NIF no se afirma hecho", true, "error", "error"],
  ["con el NIF cargando tampoco", true, "cargando", "cargando"],
  ["mientras el perfil carga se dice", "cargando", true, "cargando"],
  ["si el perfil falla se dice", "error", true, "error"],
])("senalCapacidad: %s", (_caso, perfil, nif, esperada) => {
  expect(senalCapacidad(perfil, nif)).toBe(esperada);
});

it("hayNif: hace falta al menos uno", () => {
  const nif = { id: 1, nif: "B12345678", razon_social: "Acme", principal: true, created_at: "2026-10-01T00:00:00Z" }; // pragma: allowlist secret
  expect(hayNif({ organization_id: 1, nifs: [] })).toBe(false);
  expect(hayNif({ organization_id: 1, nifs: [nif] })).toBe(true);
});

it("hayRegla: una regla pausada también cuenta, porque ya está creada", () => {
  const regla = (active: boolean): WatchlistRuleOut => ({
    id: 1,
    active,
    email: null,
    frequency: "daily",
    match_count: 0,
    solo_relanzadas: false,
    visibility: "private",
  });
  expect(hayRegla([])).toBe(false);
  expect(hayRegla([regla(false)])).toBe(true);
  expect(hayRegla([regla(true)])).toBe(true);
});

it("tienePursuits usa el total del backend, no la longitud de la página devuelta", () => {
  expect(tienePursuits({ total: 0 })).toBe(false);
  expect(tienePursuits({ total: 1 })).toBe(true);
});

it.each(PASOS)("el paso «$id» nombra su destino como lo nombra el rail", ({ destino, href }) => {
  expect(destino).toBe(findConsoleSpace(href)?.label);
});
