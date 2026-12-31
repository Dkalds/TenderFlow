import { describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import { fetchPorRuta, renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import { callUrl } from "@/test/respuesta-api";

const { organizacion } = vi.hoisted(() => ({ organizacion: { personal: false } }));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
  useOrganizacionPersonal: () => organizacion.personal,
}));

import { FichaHistorialPropio } from "@/components/ficha/ficha-historial-propio";

/** Sin nada que contar, salvo lo que diga el caso. */
function montar(respuesta: object) {
  const fetchMock = fetchPorRuta([
    /./,
    {
      licitacion_id: "EXP-1",
      identidad_conocida: true,
      organo: null,
      cpv4: null,
      con_organo: null,
      en_cpv4: null,
      oportunidades: null,
      recientes: [],
      ...respuesta,
    },
  ]);
  renderConQuery(<FichaHistorialPropio licitacionId="EXP-1" />);
  return fetchMock;
}

describe("FichaHistorialPropio", () => {
  it.each([
    ["de equipo", false, "/equipo?tab=organizacion#nif"],
    // La personal no tiene dónde declararlo: se la manda a crear la de equipo.
    ["personal", true, "/equipo?tab=organizacion#nueva-organizacion"],
  ])("sin NIF declarado en una organización %s manda a donde se arregla", async (_caso, personal, destino) => {
    organizacion.personal = personal;
    const fetchMock = montar({ identidad_conocida: false });

    expect(await screen.findByText("Declara el NIF de tu organización")).toBeInTheDocument();
    expect(screen.getByRole("link")).toHaveAttribute("href", destino);
    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/licitaciones/EXP-1/historial-propio?organization_id=7");
  });

  it("enseña lo ganado con el órgano y en el CPV, y las últimas adjudicaciones", async () => {
    montar({
      organo: "Ayuntamiento de Sevilla",
      cpv4: "7226",
      con_organo: { expedientes: 2, importe: 240000, baja_mediana_pct: 12.5, bajas_n: 2 },
      en_cpv4: { expedientes: 0, importe: 0, baja_mediana_pct: null, bajas_n: 0 },
      oportunidades: { total: 5, presentadas: 4, ganadas: 2, perdidas: 2 },
      recientes: [
        {
          licitacion_id: "EXP-VIEJO",
          titulo: "Soporte SAP 2024",
          organo_contratacion: "Ayuntamiento de Sevilla",
          fecha_adjudicacion: "2024-05-10",
          importe_adjudicado: 120000,
          baja_pct: 10,
          mismo_organo: true,
          mismo_cpv4: true,
        },
      ],
    });

    expect(await screen.findByText("2 ganadas")).toBeInTheDocument();
    // Cada ámbito dice qué cuenta: con el órgano, cualquier CPV; en el CPV, cualquier órgano.
    expect(screen.getByText("Con este órgano · cualquier CPV")).toBeInTheDocument();
    expect(screen.getByText("En el CPV 7226 · cualquier órgano")).toBeInTheDocument();
    expect(screen.getByText(/baja mediana 12,5\s?% en 2 adjudicaciones/)).toBeInTheDocument();
    expect(screen.getByText("Ninguna adjudicación")).toBeInTheDocument();
    expect(screen.getByText("5 oportunidades")).toBeInTheDocument();
    expect(screen.getByText("4 presentadas · 2 ganadas · 2 perdidas")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Soporte SAP 2024" })).toHaveAttribute("href", "/detalle?lic=EXP-VIEJO");
    expect(screen.getByText(/^mismo órgano y CPV/)).toBeInTheDocument();
  });

  it("concuerda en singular: una presentada, una perdida", async () => {
    montar({
      organo: "Ayuntamiento de Sevilla",
      oportunidades: { total: 1, presentadas: 1, ganadas: 0, perdidas: 1 },
    });

    expect(await screen.findByText("1 oportunidad")).toBeInTheDocument();
    expect(screen.getByText("1 presentada · 0 ganadas · 1 perdida")).toBeInTheDocument();
  });

  it("con identidad pero sin nada que contar lo dice, sin una rejilla vacía", async () => {
    montar({});

    expect(await screen.findByText("Todavía no has ganado nada con este órgano ni en este CPV")).toBeInTheDocument();
  });
});
