/**
 * «Configurar mi organización»: importar el perfil desde el histórico de una
 * empresa escribe con endpoints que reemplazan listas enteras, así que lo que
 * se fija es que lo que la organización ya tenía sigue en el cuerpo del PUT.
 */
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import type { Schemas } from "@/lib/api-types";
import { crearQueryClientDePrueba } from "@/test/query-client";
import type { EmpresaRow } from "../../../competencia/_hooks/use-maestro";
import { construirPropuestaEmpresa, useImportarEmpresa, type PropuestaImportacion } from "../use-importar-empresa";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-organization", () => ({ useActiveOrganizationId: () => 7 }));

const PREVIA = { organo: "AEAT", importe_eur: 90_000, anio: 2024, tecnologia: "SAP", expediente_id: "EXP-1" };
const NUEVA = { organo: "SESCAM", importe_eur: 50_000, anio: 2025, tecnologia: "SAP", expediente_id: "EXP-2" };

const AJUSTES = {
  organization_id: 7,
  tecnologias: ["SAP"],
  cpvs: ["72"],
  ccaas: ["Madrid"],
  importe_min: 30_000,
  importe_max: 500_000,
  procedimientos_excluidos: ["6"],
  tipos_organo: ["universidad"],
  datos_licitador: { domicilio: "Calle Mayor, 1", pyme: true },
};

const CAPACIDAD = {
  organization_id: 7,
  certificaciones: [{ nombre: "ISO 27001", scope: "company" }],
  facturacion: [{ ejercicio: 2025, importe_eur: 1_000_000 }],
  perfiles_equipo: [{ rol: "Consultor", anios: 5, cantidad: 3 }],
  referencias: [PREVIA],
};

const VACIA: PropuestaImportacion = { nif: null, tecnologias: [], cpvs: [], ccaas: [], referencias: [] };

/** Importa la propuesta con el hook real y devuelve los PUT, por recurso. */
async function importar(propuesta: Partial<PropuestaImportacion>) {
  const fetchMock = vi.fn((...call: unknown[]) =>
    Promise.resolve(jsonResponse(callUrl(call).endsWith("/settings") ? AJUSTES : CAPACIDAD)),
  );
  vi.stubGlobal("fetch", fetchMock);
  const client = crearQueryClientDePrueba();
  const { result } = renderHook(() => useImportarEmpresa(), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  await act(() => result.current.mutateAsync({ ...VACIA, ...propuesta }));
  return fetchMock.mock.calls
    .filter((call) => callMethod(call) === "PUT")
    .map((call) => ({
      url: callUrl(call),
      cuerpo: JSON.parse(((call as unknown[])[1] as RequestInit).body as string) as unknown,
    }));
}

afterEach(() => vi.unstubAllGlobals());

describe("useImportarEmpresa", () => {
  it("suma tecnologías, CPV y comunidades a las que ya había, y conserva el resto del ámbito", async () => {
    const puts = await importar({ tecnologias: ["ORACLE", "SAP"], cpvs: ["48"], ccaas: ["Aragón"] });

    expect(puts).toEqual([
      {
        url: "/api/v1/organizations/7/settings",
        cuerpo: {
          tecnologias: ["SAP", "ORACLE"],
          cpvs: ["72", "48"],
          ccaas: ["Madrid", "Aragón"],
          importe_min: 30_000,
          importe_max: 500_000,
          procedimientos_excluidos: ["6"],
          tipos_organo: ["universidad"],
          datos_licitador: AJUSTES.datos_licitador,
        },
      },
    ]);
  });

  it("añade las referencias nuevas sin perder el resto del perfil de capacidad", async () => {
    const puts = await importar({ referencias: [PREVIA, NUEVA] });

    expect(puts).toEqual([
      {
        url: "/api/v1/organizations/7/capabilities",
        cuerpo: {
          certificaciones: CAPACIDAD.certificaciones,
          facturacion: CAPACIDAD.facturacion,
          perfiles_equipo: CAPACIDAD.perfiles_equipo,
          referencias: [PREVIA, NUEVA],
        },
      },
    ]);
  });

  it("si todas las referencias estaban ya, no reescribe el perfil", async () => {
    expect(await importar({ referencias: [PREVIA] })).toEqual([]);
  });
});

describe("construirPropuestaEmpresa", () => {
  type Adjudicacion = Schemas["CompetitiveCompanyAwardDTO"];

  // Solo el reloj: «los tres últimos años» se cuentan desde hoy.
  beforeEach(() => void vi.useFakeTimers({ now: new Date("2026-06-15T12:00:00Z"), toFake: ["Date"] }));
  afterEach(() => void vi.useRealTimers());

  function adjudicacion(id: string, fecha: string | null): Adjudicacion {
    return {
      licitacion_id: id,
      fecha_adjudicacion: fecha,
      organo_contratacion: "AEAT",
      importe_adjudicado: 90_000,
      tecnologia: "SAP,ORACLE",
      cpv: "72000000",
      ccaa: "Madrid",
    };
  }

  it("propone como referencia lo adjudicado en los últimos tres años, una vez por expediente", () => {
    const propuesta = construirPropuestaEmpresa({ nif_canonico: " B12345678 " } as EmpresaRow, [
      adjudicacion("RECIENTE", "2026-02-01"),
      adjudicacion("RECIENTE", "2026-02-01"),
      adjudicacion("JUSTA", "2023-01-10"),
      adjudicacion("VIEJA", "2022-12-31"),
      adjudicacion("SIN-FECHA", null),
    ]);

    expect(propuesta).toEqual({
      nif: "B12345678", // pragma: allowlist secret
      tecnologias: ["SAP", "ORACLE"],
      cpvs: ["72"],
      ccaas: ["Madrid"],
      referencias: [
        { organo: "AEAT", importe_eur: 90_000, anio: 2026, tecnologia: "SAP", expediente_id: "RECIENTE" },
        { organo: "AEAT", importe_eur: 90_000, anio: 2023, tecnologia: "SAP", expediente_id: "JUSTA" },
      ],
    });
  });
});
