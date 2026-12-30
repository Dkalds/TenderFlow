/** Los bloques compartidos con el inspector de Detalle tienen sus tests; aquí se doblan y se mira solo la ficha. */
import { expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";

const h = vi.hoisted(() => ({ descripcion: "" }));

vi.mock("@/hooks/use-licitacion", () => ({
  useLicitacion: () => ({ data: { importe: 188_131, tipo_contrato: "1", descripcion: h.descripcion } }),
}));
vi.mock("@/hooks/use-meta-filters", () => ({
  useMetaFilters: () => ({
    data: { tipo_contrato: [{ codigo: "1", etiqueta: "Suministros", descripcion: "Contrato de suministro" }] },
  }),
}));
vi.mock("@/components/documentos-block", () => ({ DocumentosBlock: () => null }));
vi.mock("@/components/pliego/cambios-pliego", () => ({ CambiosPliego: () => null }));
vi.mock("@/components/eventos-timeline", () => ({ EventosTimeline: () => null }));
vi.mock("@/components/resoluciones-block", () => ({ ResolucionesBlock: () => null }));
vi.mock("@/components/tecnologias-block", () => ({ TecnologiasBlock: () => null }));
vi.mock("@/components/competitors/socios-ute", () => ({ SociosUte: () => null }));
vi.mock("@/components/ui/glosario-hint", () => ({ GlosarioHint: () => null }));

import { ExpedientePanel } from "@/components/pursuits/expediente-panel";

it("da el tipo de contrato con su etiqueta, el importe con el nombre del Resumen y la descripción", () => {
  h.descripcion = "Suscripción de 40 licencias de SAP Analytics Cloud durante dos años.";
  render(<ExpedientePanel licitacionId="0596/2026" />);
  expect(screen.getByText("Suministros")).toBeInTheDocument();
  expect(screen.getByText("Importe de licitación")).toBeInTheDocument();
  expect(screen.getByText("Descripción")).toBeInTheDocument();
  expect(screen.getByText(/40 licencias/)).toBeInTheDocument();
});

it("omite la descripción que solo repite los metadatos del anuncio", () => {
  h.descripcion = "Id licitación: 0596/2026; Órgano de Contratación: EMASESA; Importe: 188131.15 EUR; Estado: PUB";
  render(<ExpedientePanel licitacionId="0596/2026" />);
  expect(screen.queryByText("Descripción")).not.toBeInTheDocument();
  expect(screen.queryByText(/Estado: PUB/)).not.toBeInTheDocument();
});
