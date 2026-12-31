/**
 * `use-cuentas`: lo que sigue la organización activa.
 *
 * Sin `organization_id` el backend resuelve la personal, y el equipo vería otra
 * lista. Seguir y dejar de seguir se prueban con su botón
 * (`components/organos/__tests__/boton-seguir-organo.test.tsx`).
 */
import { waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { type Cuenta, useBuscarOrganos, useCuentas, useCuentasResumen } from "@/hooks/use-cuentas";
import { elegirOrganizacion, montar, org, partida, pedidas, servir } from "./entorno";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const ALCALA: Cuenta = {
  id: 7,
  organization_id: 21,
  nombre: "Ayuntamiento de Alcalá",
  organo_nombre: "Ayuntamiento de Alcalá",
  organo_norm: "ayuntamiento de alcala",
  organos: [{ id: 70, organo_nombre: "Ayuntamiento de Alcalá", organo_norm: "ayuntamiento de alcala" }],
  created_at: "2026-09-20T00:00:00Z",
};

const servirEnEquipo = (responder: Parameters<typeof servir>[0]) => servir(responder, [org(3, true), org(21)]);

describe("lecturas", () => {
  it("la lista es la de la organización activa, y no pregunta antes de saber cuál es", async () => {
    const fetchMock = servirEnEquipo(() => [ALCALA]);

    const { result } = montar(() => useCuentas());
    await waitFor(() => expect(result.current.data).toEqual([ALCALA]));

    expect(pedidas(fetchMock, "/cuentas")).toEqual(["GET /api/v1/cuentas?organization_id=21"]);
  });

  it("el resumen pregunta en la organización activa", async () => {
    const fetchMock = servirEnEquipo(() => ({}));

    const { result } = montar(() => useCuentasResumen());
    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(pedidas(fetchMock, "/cuentas")).toEqual(["GET /api/v1/cuentas/resumen?organization_id=21"]);
  });

  it("el buscador no pregunta con menos de tres letras y luego sí, con el término", async () => {
    const candidato = { organo_nombre: "Pleno del Ayuntamiento de Soria", expedientes: 12, cuenta_id: null };
    const fetchMock = servirEnEquipo(() => [candidato]);
    // Con la organización ya elegida, como quien escribe con la pantalla cargada.
    elegirOrganizacion(21);

    const { result, rerender } = montar((termino: string) => useBuscarOrganos(termino), { initialProps: "so" });
    expect(result.current).toMatchObject({ activa: false, candidatos: [], isFetching: false });

    rerender("soria");
    await waitFor(() => expect(result.current.candidatos).toEqual([candidato]));
    expect(pedidas(fetchMock, "buscar-organos").map(partida)).toEqual([
      ["GET /api/v1/cuentas/buscar-organos", { q: "soria", organization_id: "21" }],
    ]);
  });
});
