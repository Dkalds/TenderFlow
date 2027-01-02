/** CU-36 — la ficha de un acuerdo marco, un sistema dinámico o un contrato basado en ellos. */
import { describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import { fetchPorRuta, renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import type { MarcoDeLicitacion } from "@/lib/api-types";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import type { SistemaContratacion } from "@/lib/sistema-contratacion";
import { callUrl } from "@/test/respuesta-api";

vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
}));

import { FichaMarco } from "@/components/ficha/ficha-marco";

/** Monta la ficha de un expediente de ese sistema con lo que responde `GET /licitaciones/{id}/marco`. */
function montar(sistema: SistemaContratacion | null, respuesta: Partial<MarcoDeLicitacion> = {}) {
  const fetchMock = fetchPorRuta([/./, { licitacion_id: "AM-1", sistema, identidad_conocida: true, ...respuesta }]);
  const { container } = renderConQuery(
    <FichaMarco licitacion={{ id_externo: "AM-1", sistema_contratacion: sistema } as LicitacionDetail} />,
  );
  return { container, fetchMock };
}

const CON_ADMITIDOS = {
  admitidos_total: 2,
  admitidos: [
    { nombre: "Mi Empresa SL", nif: "B11223344", lotes: ["1", "2"], es_tu_organizacion: true },
    { nombre: "Rival Uno SA", nif: "A28000001", lotes: ["1"], es_tu_organizacion: false },
  ],
  organizacion_admitida: true,
};
const SIN_ADMITIDOS = { admitidos_total: 0, admitidos: [], organizacion_admitida: null };

describe("FichaMarco", () => {
  it.each([null, "ninguno"] as const)("un expediente corriente (%s) no pinta nada ni pide nada", (sistema) => {
    const { container, fetchMock } = montar(sistema);

    expect(container).toBeEmptyDOMElement();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("en un acuerdo marco dice cuántas empresas están admitidas y que la tuya es una", async () => {
    const { fetchMock } = montar("marco", {
      ...CON_ADMITIDOS,
      vigencia: { fecha_fin: "2027-03-12", origen: "estimada_inicio", dias_restantes: 122 },
    });

    expect(await screen.findByText("2 empresas")).toBeInTheDocument();
    expect(callUrl(fetchMock.mock.calls[0])).toBe("/api/v1/licitaciones/AM-1/marco?organization_id=7");
    expect(screen.getByRole("heading", { name: "Acuerdo marco" })).toBeInTheDocument();
    expect(screen.getByText("Está admitida")).toBeInTheDocument();
    // La fecha calculada se rotula como estimada, igual que en Renovaciones.
    expect(screen.getByText(/^Hasta el /)).toBeInTheDocument();
    expect(screen.getByText("estimada")).toBeInTheDocument();
    expect(screen.getByText("Quedan 122 días")).toBeInTheDocument();
    expect(screen.getByText("Ver las 2 empresas admitidas")).toBeInTheDocument();
    expect(screen.getByText("Tu organización · Lotes 1, 2")).toBeInTheDocument();
  });

  it("sin basados que lo citen dice sin dato, no cero", async () => {
    montar("marco", { ...CON_ADMITIDOS, organizacion_admitida: false, basados_total: null });

    expect(await screen.findByText("No está entre los admitidos")).toBeInTheDocument();
    expect(screen.getByText(/No todas las fuentes publican de qué acuerdo marco cuelga cada uno/)).toBeInTheDocument();
    expect(screen.queryByText(/contratos? lo citan?/)).not.toBeInTheDocument();
  });

  it("enseña los contratos basados que lo citan, con enlace a su ficha", async () => {
    montar("marco", {
      ...CON_ADMITIDOS,
      basados_total: 14,
      basados: [
        {
          licitacion_id: "ted:684052-2026",
          titulo: "Servicios de nube para la Consejería",
          organo_contratacion: "Consejería de Digitalización",
          importe: 120000,
          fecha_publicacion: "2026-10-12",
        },
      ],
    });

    expect(await screen.findByText("14 contratos lo citan")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Servicios de nube para la Consejería" })).toHaveAttribute(
      "href",
      "/detalle?lic=ted%3A684052-2026",
    );
    expect(screen.getByText("Son los 1 más recientes de 14.")).toBeInTheDocument();
  });

  it("en un SDA separa lo que la fuente enlaza de lo que adjudicó su órgano, y dice que se puede entrar", async () => {
    montar("sda", {
      ...SIN_ADMITIDOS,
      admite_empresas: true,
      basados_total: 3,
      basados: [],
      negocio_enlazado: { contratos: 1, importe: 20000 },
      negocio_del_organo: { contratos: 6, importe: 751386 },
      ultimos_del_organo: [
        {
          licitacion_id: "B-1",
          titulo: "Licencias de ofimática",
          importe_adjudicado: 120000,
          fecha_adjudicacion: "2026-11-20",
        },
      ],
    });

    expect(await screen.findByText(/^Admite empresas nuevas mientras dure/)).toBeInTheDocument();
    expect(screen.getByText(/^Adjudicado en 12 meses: 20\.000\s€ en 1 contrato\. Solo los que/)).toBeInTheDocument();
    expect(screen.getByText("Contratos basados en sistemas dinámicos de este órgano, en 12 meses")).toBeInTheDocument();
    expect(screen.getByText(/^751\.386\s€ en 6 contratos$/)).toBeInTheDocument();
    expect(screen.getByText(/La fuente no dice si salen de este sistema dinámico o de otro/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Licencias de ofimática" })).toHaveAttribute("href", "/detalle?lic=B-1");
    expect(screen.getByText(/^120\.000\s€ · adjudicado el /)).toBeInTheDocument();
    expect(screen.getByText("Son los 1 más recientes de 6.")).toBeInTheDocument();
  });

  it("sin nada adjudicado por su órgano dice sin dato, no cero", async () => {
    montar("marco", { ...SIN_ADMITIDOS, negocio_enlazado: null, negocio_del_organo: null });

    expect(await screen.findByText("No hay aquí ninguno adjudicado en ese tiempo.")).toBeInTheDocument();
    expect(screen.queryByText(/Admite empresas nuevas/)).not.toBeInTheDocument();
    expect(screen.queryByText(/0\s€|0 contratos/)).not.toBeInTheDocument();
  });

  it("sin saber qué órgano es no dice que no haya ninguno: no se ha podido contar", async () => {
    montar("sda", { ...SIN_ADMITIDOS, negocio_enlazado: null, negocio_del_organo: null, sin_organo: true });

    expect(await screen.findByText(/^Su órgano no está identificado/)).toBeInTheDocument();
    expect(screen.queryByText(/No hay aquí ninguno/)).not.toBeInTheDocument();
  });

  it("un marco que aún se licita enseña la duración publicada, no «sin dato»", async () => {
    montar("marco", {
      ...SIN_ADMITIDOS,
      vigencia: {
        fecha_fin: null,
        origen: "desconocida",
        dias_restantes: null,
        duracion_valor: 4,
        duracion_unidad: "ANN",
      },
    });

    expect(await screen.findByText("4 años")).toBeInTheDocument();
    expect(screen.getByText(/Todavía sin fecha de fin/)).toBeInTheDocument();
    expect(screen.queryByText("La fuente no publica fecha de fin ni duración.")).not.toBeInTheDocument();
  });

  it("sin NIF declarado manda a declararlo en vez de decir que no estás", async () => {
    montar("marco", { ...CON_ADMITIDOS, identidad_conocida: false, organizacion_admitida: null });

    const enlace = await screen.findByRole("link", { name: "Declara el NIF de tu organización" });
    expect(enlace).toHaveAttribute("href", "/equipo?tab=organizacion#nif");
    expect(screen.queryByText("No está entre los admitidos")).not.toBeInTheDocument();
  });

  it("con admitidos sin NIF publicado no afirma que no estás", async () => {
    montar("marco", {
      admitidos_total: 1,
      admitidos: [{ nombre: "Empresa X", lotes: [], es_tu_organizacion: false }],
      organizacion_admitida: null,
    });

    expect(await screen.findByText(/no se puede descartar que seas uno de ellos/)).toBeInTheDocument();
  });

  it("un sistema dinámico sin adjudicar ni duración lo dice", async () => {
    montar("sda", {
      ...SIN_ADMITIDOS,
      vigencia: { fecha_fin: null, origen: "desconocida", dias_restantes: null },
    });

    expect(await screen.findByText(/En un sistema dinámico las fuentes casi nunca las publican/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Sistema dinámico de adquisición" })).toBeInTheDocument();
    expect(screen.getByText("La fuente no publica fecha de fin ni duración.")).toBeInTheDocument();
    expect(screen.queryByText(/^Ver l/)).not.toBeInTheDocument();
  });

  it("un basado con su marco dice cuántos admitidos compiten y si estás entre ellos", async () => {
    montar("basado_marco", {
      ...CON_ADMITIDOS,
      marco: {
        licitacion_id: "ted:649072-2024",
        titulo: "Acuerdo marco de servicios de nube",
        organo_contratacion: "Agencia para la Administración Digital",
        sistema: "marco",
      },
      vigencia: { fecha_fin: "2026-12-01", origen: "real", dias_restantes: 21 },
    });

    expect(await screen.findByText("2 empresas")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Contrato basado en un acuerdo marco" })).toBeInTheDocument();
    // La cifra es la del marco entero: el enlace no dice de qué lote cuelga el basado.
    expect(screen.getByText("Admitidos en su acuerdo marco")).toBeInTheDocument();
    expect(screen.getByText(/Son los de todos sus lotes/)).toBeInTheDocument();
    expect(screen.getByText("Está admitida")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Acuerdo marco de servicios de nube" })).toHaveAttribute(
      "href",
      "/detalle?lic=ted%3A649072-2024",
    );
    expect(screen.getByText("Vigencia del acuerdo marco")).toBeInTheDocument();
  });

  it("un basado cuyo marco aún no consta como marco lo enlaza sin contar admitidos", async () => {
    montar("basado_marco", {
      marco: { licitacion_id: "ted:649072-2024", titulo: "Servicios de nube (2 lotes)", sistema: null },
      admitidos_total: null,
    });

    expect(await screen.findByRole("link", { name: "Servicios de nube (2 lotes)" })).toBeInTheDocument();
    expect(screen.getByText("Todavía no se conocen los admitidos de su acuerdo marco.")).toBeInTheDocument();
    expect(screen.queryByText("Tu organización")).not.toBeInTheDocument();
  });

  it("un basado cuyo marco no está aquí da su referencia y deja los admitidos sin dato", async () => {
    montar("basado_marco", { marco: null, marco_referencia: "TED 111111-2020" });

    expect(await screen.findByText(/Su marco es el aviso TED 111111-2020/)).toBeInTheDocument();
    expect(screen.queryByText(/empresas?$/)).not.toBeInTheDocument();
  });

  it("un basado sin enlace publicado lo dice, sin deducirlo del título", async () => {
    montar("basado_sda", { marco: null, marco_referencia: null });

    expect(await screen.findByText(/no publica de qué sistema dinámico cuelga este contrato/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Contrato basado en un sistema dinámico" })).toBeInTheDocument();
    expect(screen.getByText(/Solo pueden presentar oferta las empresas ya admitidas/)).toBeInTheDocument();
    expect(screen.getAllByText("Sin dato", { exact: false }).length).toBeGreaterThanOrEqual(2);
  });
});
