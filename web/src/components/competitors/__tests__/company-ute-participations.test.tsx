import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { CompanyUteParticipation } from "../company-profile-types";
import { CompanyUteParticipations } from "../company-ute-participations";

const BETA = "UTE Ejemplo Digital - Sistemas Beta";
const GAMMA = "UTE Ejemplo Digital - Redes Gamma";
const participations: CompanyUteParticipation[] = [
  { ute_empresa_id: 42, ute_nombre: BETA, otros_miembros: ["Sistemas Beta"], contratos: 2, importe_total: 180000 },
  { ute_empresa_id: 43, ute_nombre: GAMMA, otros_miembros: [], contratos: 1, importe_total: 90000 },
];

describe("CompanyUteParticipations", () => {
  it("renders nothing when the company is not a member of any UTE", () => {
    const { container } = render(<CompanyUteParticipations participations={[]} companyName="Ejemplo Digital" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lists every UTE with its own dossier, activity and other members", () => {
    render(<CompanyUteParticipations participations={participations} companyName="Ejemplo Digital" />);

    for (const texto of [
      "Participación en UTEs",
      GAMMA,
      "Sistemas Beta",
      "Sin otros miembros identificados",
      "2 adjudicaciones de la UTE",
      "1 adjudicación de la UTE",
    ]) {
      expect(screen.getByText(texto)).toBeInTheDocument();
    }
    expect(screen.getByRole("link", { name: BETA })).toHaveAttribute("href", "/competencia/empresa/42");
  });

  it("states that the amounts are additional, and never adds them up", () => {
    render(<CompanyUteParticipations participations={participations} companyName="Ejemplo Digital" />);

    const note = screen.getByRole("note");
    expect(note).toHaveTextContent("Importes adicionales, no un desglose de los totales");
    expect(note).toHaveTextContent(/Nada de lo que aparece aquí está incluido en el importe adjudicado/i);
    expect(note).toHaveTextContent(/contaría el mismo dinero dos veces/i);
    expect(
      screen.getByText(/Los totales del dossier miden solo lo adjudicado directamente a Ejemplo Digital/),
    ).toBeInTheDocument();
    // 270.000 € sería la suma prohibida de las dos UTE.
    expect(screen.queryByText(/270/)).not.toBeInTheDocument();
  });
});
