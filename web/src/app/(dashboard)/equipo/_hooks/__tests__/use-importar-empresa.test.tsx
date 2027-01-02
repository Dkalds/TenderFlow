/**
 * «Configurar mi organización»: importar el perfil desde el histórico de una
 * empresa escribe con endpoints que reemplazan listas enteras, así que lo que
 * se fija es que lo que la organización ya tenía sigue en el cuerpo del PUT.
 */
import { describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { organizationKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { escrituras, servir } from "@/test/respuesta-api";
import { DEL_CCN, propuesta } from "../../__tests__/propuesta";
import { deLaPropuesta, useImportarEmpresa, type PropuestaImportacion } from "../use-importar-empresa";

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

  it("lo demás que se marcó va en el mismo PUT, también sin ninguna tecnología", async () => {
    const marcado = { ccaas: ["Aragón"], importe_min: 40_000, datos_licitador: { pyme: false } };
    expect(await importar(marcado)).toEqual([["PUT", "/api/v1/organizations/7/settings", marcado]]);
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

  it("los certificados van con las referencias en un solo PUT, y lo dice", async () => {
    const { certificaciones } = DEL_CCN;
    const escrito = await importar({ certificaciones, referencias: [NUEVA] });
    expect(escrito).toEqual([
      [
        "PUT",
        "/api/v1/organizations/7/capabilities",
        {
          certificaciones: [...CAPACIDAD.certificaciones, ...certificaciones],
          facturacion: CAPACIDAD.facturacion,
          perfiles_equipo: CAPACIDAD.perfiles_equipo,
          referencias: [PREVIA, NUEVA],
        },
      ],
    ]);
    expect(vi.mocked(toast.success).mock.lastCall?.[1]?.description).toBe("1 referencias · ENS, categoría media.");
  });

  it("un ENS que ya estaba declarado no se repite", async () => {
    const { certificaciones } = DEL_CCN;
    RESPUESTAS.capabilities = { ...CAPACIDAD, certificaciones };
    try {
      expect(await importar({ certificaciones })).toEqual([]);
      // Renovado: otra caducidad es otro certificado.
      const renovado = { ...certificaciones[0], vigente_hasta: "2030-12-17" };
      const [[, , cuerpo]] = await importar({ certificaciones: [renovado] });
      expect(cuerpo).toMatchObject({ certificaciones: [...certificaciones, renovado] });
    } finally {
      RESPUESTAS.capabilities = CAPACIDAD;
    }
  });

  it("da por viejo lo que muestran los paneles de la pestaña: guardarlo borraría lo importado", async () => {
    const cliente = crearQueryClientDePrueba();
    const claves = [organizationKeys.nifs(7), organizationKeys.capabilities(7), organizationKeys.settings(7)];
    for (const clave of claves) cliente.setQueryData(clave, {});

    await importar({ tecnologias: ["ORACLE"] }, cliente);

    for (const clave of claves) expect(cliente.getQueryState(clave)?.isInvalidated, String(clave)).toBe(true);
  });
});

it("de la propuesta lleva todas sus tecnologías, y ni comunidades ni CPV", () => {
  const siete = ["SAP", "ORACLE", "CRM", "ERP", "GIS", "IBM", "SAGE"];
  const de = propuesta({ tecnologias: siete.map((tecnologia) => ({ tecnologia, contratos: 1 })) });
  expect(deLaPropuesta(de)).toEqual({
    nif: de.nif,
    razon_social: "ACME SERVICIOS SL",
    tecnologias: siete,
    referencias: de.referencias,
  });
});
