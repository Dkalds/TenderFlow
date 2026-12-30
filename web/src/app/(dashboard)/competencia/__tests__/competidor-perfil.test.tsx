import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import type { CompanyProfileData } from "@/components/competitors/company-profile-types";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";

const { fetchWithAuth } = vi.hoisted(() => ({ fetchWithAuth: vi.fn() }));
vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 1,
  organizacionResuelta: () => true,
}));
// «Vigilar» es `SeguirBoton`: aquí se mira el perfil, no el seguimiento.
vi.mock("@/hooks/use-seguimiento", () => ({ useSeguimiento: () => ({ ids: new Set<string>(), sigue: () => false }) }));

import { CompetidorPerfil } from "../_components/competidor-perfil";
import { ACME, GAMMA } from "./competidores-fixtures";

const desglose = (label: string, cuota_empresa_pct: number, contratos = 1) => ({
  codigo: null,
  label,
  contratos,
  importe: 0,
  cuota_empresa_pct,
});
const PERFIL = {
  empresa: { empresa_id: 1, nombre: "Acme Sistemas", es_ute: false },
  totales: { contratos: 10, importe_total: 1_000_000, baja_media_pct: 20, organos: 9, territorios: 3 },
  posicion_mercado: { rank: 2, empresas: 214, cuota_pct: 38 },
  comparacion: { variacion_contratos_pct: 25, variacion_importe_pct: 25 },
  concentracion_clientes: { organo_principal: "Ministerio A", top1_importe_pct: 40 },
  por_ccaa: [desglose("Madrid", 60, 6), desglose("Cataluña", 25, 3), desglose("Extranjero", 15, 1)],
  organos_principales: [desglose("Ministerio A", 40), desglose("Agencia B", 20), desglose("Ayuntamiento C", 10)],
  por_anio: [
    { anio: 2023, contratos: 4, importe: 400_000 },
    { anio: 2024, contratos: 6, importe: 600_000 },
  ],
} as CompanyProfileData;

/** Lo que responde «Contra ti»: un expediente en común por resultado. */
function contraMi(...resultados: Schemas["Batalla"]["resultado"][]) {
  const batallas = resultados.map((resultado, i) => ({ licitacion_id: `LIC-${i}`, titulo: `Exp. ${i}`, resultado }));
  fetchWithAuth.mockResolvedValue({ empresa_key: "1", n: batallas.length, ventana: "últimos 24 meses", batallas });
}

function montar(props: Partial<React.ComponentProps<typeof CompetidorPerfil>> = {}) {
  render(
    <CompetidorPerfil
      empresa={ACME}
      rango={2}
      ordenTxt="importe"
      totalEmpresas={214}
      empresaId={1}
      empresaIds={[1]}
      perfil={PERFIL}
      isLoading={false}
      enDuelo={false}
      onClose={vi.fn()}
      {...props}
    />,
    { wrapper: conProveedores() },
  );
}

beforeEach(() => {
  fetchWithAuth.mockReset();
  contraMi();
});

describe("CompetidorPerfil", () => {
  it("dice quién es, qué puesto ocupa, dónde gana y quién le compra", () => {
    montar();
    expect(screen.getByRole("heading", { level: 2, name: "Acme Sistemas" })).toBeInTheDocument();
    expect(screen.getByText("Perfil del competidor · n.º 2 de 214 por importe")).toBeInTheDocument();
    // La cuota y el puesto salen los dos del perfil: la fila del ranking dice 40 %.
    expect(screen.getByText("38,0% · n.º 2")).toBeInTheDocument();
    expect(screen.getByText("Entre 214 empresas")).toBeInTheDocument();

    // Una comunidad sin casilla no se pierde: se dice fuera del mapa.
    expect(screen.getByText(/Madrid 60% · Cataluña 25%/)).toBeInTheDocument();
    expect(screen.getByText(/fuera del mapa: Extranjero 15%/)).toBeInTheDocument();
    expect(screen.getByText("3 territorios")).toBeInTheDocument();

    // 40 + 20 + 10 = 70 con nombre; los otros 6 de sus 9 órganos se llevan lo que falta hasta 100.
    const quien = within(screen.getByRole("heading", { name: "Quién le compra" }).closest("section")!);
    expect(quien.getByText("Otros 6 órganos").closest("li")).toHaveTextContent("30%");
    expect(quien.getByText("Ministerio A").closest("li")).toHaveTextContent("40%");
  });

  it("«Contra ti» está a la vista, con el recuento de cada resultado", async () => {
    contraMi("ellos_ganaron", "ellos_ganaron", "ganamos", "sin_resolver");
    montar();
    expect(await screen.findByText("Ganaron ellos: 2")).toBeInTheDocument();
    expect(screen.getByText("Ganamos: 1")).toBeInTheDocument();
    expect(screen.getByText("Sin resolver: 1")).toBeInTheDocument();
    expect(screen.queryByText(/^Perdimos:/)).not.toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Expedientes en común" })).getAllByRole("listitem")).toHaveLength(4);
    expect(screen.getByText("4 en común en los últimos 24 meses")).toBeInTheDocument();
  });

  it("cruza «Contra ti» y enlaza el análisis con todas las identidades del grupo; sin nada en común lo dice", async () => {
    montar({ empresaId: 7, empresaIds: [7, 8, 9] });
    expect(await screen.findByText(/no presentó oferta en ningún expediente/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Expedientes en común" })).not.toBeInTheDocument();
    const url = new URL(String(fetchWithAuth.mock.calls[0][0]), "http://localhost");
    expect(url.pathname).toBe("/api/v1/competitive/empresas/7/contra-mi");
    expect(url.searchParams.get("empresa_ids")).toBe("7,8,9");
    expect(screen.getByRole("link", { name: "Ver análisis y listado completo" })).toHaveAttribute(
      "href",
      "/competencia/empresa/7?ids=7,8,9",
    );
  });

  it("mientras llega el perfil, las cifras son las de la fila del ranking", () => {
    montar({ perfil: undefined, isLoading: true });
    expect(screen.getByText("40,0%")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Dónde gana" })).not.toBeInTheDocument();
  });

  it("una empresa sin identidad en el maestro lo dice y no pide nada", () => {
    montar({ empresa: GAMMA, empresaId: undefined, empresaIds: [], perfil: undefined });
    expect(screen.getByRole("heading", { name: "Sin identidad en el maestro de empresas" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Buscarla en Empresas" })).toHaveAttribute(
      "href",
      "/competencia?vista=empresas&q=Gamma%20Redes",
    );
    expect(fetchWithAuth).not.toHaveBeenCalled();
    // Gamma no trae baja media: la celda lleva la raya, no un 0 %.
    expect(screen.getByText("Baja media").closest("[data-slot=stat-cell]")).toHaveTextContent("—");
  });

  it("si el perfil falla lo dice, con su reintento", () => {
    const onRetry = vi.fn();
    montar({ perfil: undefined, error: new Error("boom"), onRetry });
    expect(screen.getByText("No se pudo cargar el perfil")).toBeInTheDocument();
    screen.getByRole("button", { name: "Reintentar" }).click();
    expect(onRetry).toHaveBeenCalled();
  });
});
