/**
 * «Configurar mi organización»: importar el perfil desde el histórico de una
 * empresa escribe con endpoints que reemplazan listas enteras, así que lo que
 * se fija es que lo que la organización ya tenía sigue en el cuerpo del PUT.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { organizationKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, servir } from "@/test/respuesta-api";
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

const VACIA: PropuestaImportacion = { nif: null, tecnologias: [], referencias: [] };

const NIF_PREVIO = { nif: "B12345678", razon_social: "Acme SL", principal: true }; // pragma: allowlist secret
const RESPUESTAS: Record<string, object> = {
  settings: AJUSTES,
  capabilities: CAPACIDAD,
  nifs: { organization_id: 7, nifs: [{ id: 1, ...NIF_PREVIO, created_at: "2026-10-01T00:00:00Z" }] },
};

/** Importa la propuesta con el hook real y devuelve lo que se escribió. */
async function importar(propuesta: Partial<PropuestaImportacion>, cliente = crearQueryClientDePrueba()) {
  const api = servir((url) => RESPUESTAS[url.split("/").at(-1)!]);
  const { result } = renderHook(() => useImportarEmpresa(), { wrapper: conProveedores(cliente) });
  await act(() => result.current.mutateAsync({ ...VACIA, ...propuesta }));
  return escrituras(api);
}

describe("useImportarEmpresa", () => {
  it("suma las tecnologías a las que había y no toca nada más del ámbito", async () => {
    expect(await importar({ tecnologias: ["ORACLE", "SAP"] })).toEqual([
      ["PUT", "/api/v1/organizations/7/settings", { tecnologias: ["SAP", "ORACLE"] }],
    ]);
    expect(vi.mocked(toast.success).mock.lastCall?.[1]?.description).toBe("2 tecnologías y alerta diaria lista.");
  });

  it("sin tecnologías no dice que haya una alerta", async () => {
    await importar({ nif: "B87654321" }); // pragma: allowlist secret
    expect(vi.mocked(toast.success).mock.lastCall?.[1]?.description).toBe("NIF B87654321.");
  });

  it("añade las referencias nuevas sin perder el resto del perfil de capacidad", async () => {
    const escrito = await importar({ referencias: [PREVIA, NUEVA] });

    expect(escrito).toEqual([
      [
        "PUT",
        "/api/v1/organizations/7/capabilities",
        {
          certificaciones: CAPACIDAD.certificaciones,
          facturacion: CAPACIDAD.facturacion,
          perfiles_equipo: CAPACIDAD.perfiles_equipo,
          referencias: [PREVIA, NUEVA],
        },
      ],
    ]);
  });

  it("añade el NIF con la forma de la API, sin quitar la razón social ni el principal de los que había", async () => {
    const nuevo = "B87654321"; // pragma: allowlist secret
    expect(await importar({ nif: nuevo })).toEqual([
      ["PUT", "/api/v1/organizations/7/nifs", { nifs: [NIF_PREVIO, { nif: nuevo, principal: false }] }],
    ]);
    expect(await importar({ nif: NIF_PREVIO.nif })).toEqual([]);
  });

  it("la recién creada lo recibe en la suya aunque la activa sea otra, y su primer NIF es el principal", async () => {
    const api = servir(() => ({ organization_id: 9, nifs: [] }));
    const { result } = renderHook(() => useImportarEmpresa(), { wrapper: conProveedores() });
    const nuevo = { nif: "B87654321", razon_social: "Nueva SL" }; // pragma: allowlist secret
    await act(() => result.current.mutateAsync({ ...VACIA, ...nuevo, organizationId: 9 }));
    expect(escrituras(api)).toEqual([
      ["PUT", "/api/v1/organizations/9/nifs", { nifs: [{ ...nuevo, principal: true }] }],
    ]);
  });

  it("si todas las referencias estaban ya, no reescribe el perfil", async () => {
    expect(await importar({ referencias: [PREVIA] })).toEqual([]);
  });

  it("da por viejo lo que muestran los paneles de la pestaña: guardarlo borraría lo importado", async () => {
    const cliente = crearQueryClientDePrueba();
    const claves = [organizationKeys.nifs(7), organizationKeys.capabilities(7), organizationKeys.settings(7)];
    for (const clave of claves) cliente.setQueryData(clave, {});

    await importar({ tecnologias: ["ORACLE"] }, cliente);

    for (const clave of claves) expect(cliente.getQueryState(clave)?.isInvalidated, String(clave)).toBe(true);
  });
});

describe("construirPropuestaEmpresa", () => {
  type Adjudicacion = Schemas["CompetitiveCompanyAwardDTO"];

  // Solo el reloj: «los tres últimos años» se cuentan desde hoy.
  beforeEach(() => void vi.useFakeTimers({ now: new Date("2026-06-15T12:00:00Z"), toFake: ["Date"] }));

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
    const empresa = { nif_canonico: " B12345678 ", nombre_canonico: "ACME SL" } as EmpresaRow;
    const propuesta = construirPropuestaEmpresa(empresa, [
      adjudicacion("RECIENTE", "2026-02-01"),
      adjudicacion("RECIENTE", "2026-02-01"),
      adjudicacion("JUSTA", "2023-01-10"),
      adjudicacion("VIEJA", "2022-12-31"),
      adjudicacion("SIN-FECHA", null),
    ]);

    expect(propuesta).toEqual({
      nif: "B12345678", // pragma: allowlist secret
      razon_social: "ACME SL",
      tecnologias: ["SAP", "ORACLE"],
      referencias: [
        { organo: "AEAT", importe_eur: 90_000, anio: 2026, tecnologia: "SAP", expediente_id: "RECIENTE" },
        { organo: "AEAT", importe_eur: 90_000, anio: 2023, tecnologia: "SAP", expediente_id: "JUSTA" },
      ],
    });
  });

  it("propone todas sus tecnologías, también pasada la quinta", () => {
    const siete = ["SAP", "ORACLE", "CRM", "ERP", "GIS", "IBM", "SAGE"];
    const contratos = siete.map((tecnologia) => ({ ...adjudicacion(tecnologia, "2026-02-01"), tecnologia }));
    expect(construirPropuestaEmpresa({} as EmpresaRow, contratos).tecnologias).toEqual(siete);
  });
});
