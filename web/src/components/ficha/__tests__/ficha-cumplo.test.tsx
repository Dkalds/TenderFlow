import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { fetchPorRuta } from "@/components/pliego/__tests__/pliego-render";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { conProveedores } from "@/test/proveedores";
import { callUrl } from "@/test/respuesta-api";

vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
}));
vi.mock("@/components/competitors/socios-ute", () => ({
  SociosUte: ({ cpv }: { cpv: string | null }) => <p>Socios del CPV {cpv}</p>,
}));

import { FichaCumplo } from "@/components/ficha/ficha-cumplo";

const LICITACION = { id_externo: "PA-S 2026/1", cpv: "72267000", ccaa: "Andalucía" } as LicitacionDetail;

const familia = (etiqueta: string, veredicto: string, requisitos: string[]) => ({
  familia: "certifications",
  etiqueta,
  veredicto,
  sin_hechos: false,
  fuente: "pliego",
  items: requisitos.map((requisito) => ({
    familia: "certifications",
    requisito,
    veredicto,
    motivo: "La organización no la declara.",
    evidencia: [],
    dato_organizacion: null,
    fuente: "pliego",
  })),
});

const checklist = (cumple: number, noCumple: number, extra: object = {}) => ({
  licitacion_id: "PA-S 2026/1",
  organization_id: 7,
  ficha_estado: "completed",
  extraction_version: "tender-facts-v8",
  ficha_actualizada: "2026-10-30",
  familias: [familia("Certificaciones", noCumple > 0 ? "no_cumple" : "cumple", ["ISO 27001"])],
  total_requisitos: cumple + noCumple,
  cumple,
  no_cumple: noCumple,
  desconocido: 0,
  requisitos_extraidos: cumple + noCumple,
  desconocido_extraidos: 0,
  usa_condiciones_oficiales: false,
  condiciones_actualizadas: null,
  ...extra,
});

/** Monta la ficha con el checklist en su URL; los documentos del pliego, vacíos. */
function montar(respuesta: unknown) {
  const fetchMock = fetchPorRuta([/\/checklist/, respuesta], [/./, { items: [] }]);
  return { fetchMock, ...render(<FichaCumplo licitacion={LICITACION} />, { wrapper: conProveedores() }) };
}

describe("FichaCumplo", () => {
  it("pide el checklist del expediente para la organización activa y da los conteos", async () => {
    const { fetchMock } = montar(checklist(1, 0));

    expect(await screen.findByRole("status")).toHaveTextContent("De 1 requisito, cumples 1 y no cumples 0.");
    const urls = fetchMock.mock.calls.map((call) => callUrl(call));
    expect(urls).toContain("/api/v1/licitaciones/PA-S%202026%2F1/checklist?organization_id=7");
    expect(screen.queryByText(/Socios del CPV/)).toBeNull();
  });

  it("si algo no se cumple, dice qué y por qué, y propone socios para ir en UTE", async () => {
    montar(checklist(0, 1));

    expect(await screen.findByText("Socios del CPV 72267000")).toBeInTheDocument();
    expect(screen.getByText("ISO 27001").closest("li")).toHaveTextContent("La organización no la declara.");
  });

  it("sin capacidad declarada lo resume una vez, con un solo enlace, sin repetir los requisitos", async () => {
    montar(
      checklist(0, 0, {
        familias: [familia("Equipo requerido", "desconocido", ["Jefe de proyecto", "Consultor SAP"])],
        requisitos_extraidos: 2,
        desconocido_extraidos: 2,
      }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Todavía no se puede contrastar ninguno de los 2 requisitos.",
    );
    // No todo lo que queda sin contrastar es un dato tuyo: aquí no se afirma.
    expect(screen.queryByText(/Falta tu dato/)).not.toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Completar la capacidad/ })).toHaveLength(1);
    // La lista entera va justo debajo, en Requisitos, y cada uno con su motivo.
    expect(screen.queryByText("Consultor SAP")).not.toBeInTheDocument();
  });

  it("con un solo requisito sin contrastar no dice «ninguno de los 1»", async () => {
    montar(
      checklist(0, 0, {
        familias: [familia("Solvencia económica", "desconocido", [])],
        requisitos_extraidos: 1,
        desconocido_extraidos: 1,
      }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(/^Todavía no se puede contrastar el requisito\.$/);
  });

  it("sin requisitos con los que comparar lo dice en vez de enseñar ceros", async () => {
    montar(checklist(0, 0, { ficha_estado: null, familias: [] }));

    expect(await screen.findByText(/^Todavía no hay requisitos con los que comparar/)).toBeInTheDocument();
    // El botón de extraer el pliego está justo debajo, en Requisitos: aquí no se repite.
    expect(screen.queryByRole("button", { name: "Extraer pliego" })).toBeNull();
  });
});
