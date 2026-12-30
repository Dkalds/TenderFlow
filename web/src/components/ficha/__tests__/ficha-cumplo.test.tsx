import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { fetchPorRuta } from "@/components/pliego/__tests__/pliego-render";
import { callUrl } from "@/hooks/__tests__/fetch-call";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { conProveedores } from "@/test/proveedores";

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

afterEach(() => vi.unstubAllGlobals());

describe("FichaCumplo", () => {
  it("pide el checklist del expediente para la organización activa y da los conteos", async () => {
    const { fetchMock } = montar(checklist(1, 0));

    expect(await screen.findByRole("status")).toHaveTextContent("De 1 requisito, cumples 1 y no cumples 0.");
    const urls = fetchMock.mock.calls.map((call) => callUrl(call));
    expect(urls).toContain("/api/v1/licitaciones/PA-S%202026%2F1/checklist?organization_id=7");
    expect(screen.queryByText(/Socios del CPV/)).toBeNull();
  });

  it("si algo no se cumple, propone socios para ir en UTE y deja abierta la familia que hay que leer", async () => {
    const { container } = montar(checklist(0, 1));

    expect(await screen.findByText("Socios del CPV 72267000")).toBeInTheDocument();
    expect(screen.getByText(/No cumples un requisito/)).toBeInTheDocument();
    expect(container.querySelector("details")).toHaveAttribute("open");
  });

  it("sin capacidad declarada lo resume arriba, con un solo enlace, y pliega las familias", async () => {
    const { container } = montar(
      checklist(0, 0, {
        familias: [familia("Equipo requerido", "desconocido", ["Jefe de proyecto", "Consultor SAP"])],
        requisitos_extraidos: 2,
        desconocido_extraidos: 2,
      }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Todavía no se puede contrastar ninguno de los 2 requisitos.",
    );
    expect(screen.getByText(/Falta tu dato en equipo requerido\./)).toBeInTheDocument();
    // Uno arriba y otro al pie de la familia, no uno por requisito.
    expect(screen.getAllByRole("link", { name: /Completar la capacidad/ })).toHaveLength(2);
    expect(container.querySelector("details")).not.toHaveAttribute("open");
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

    expect(await screen.findByText("Todavía no hay requisitos con los que comparar")).toBeInTheDocument();
    // El pliego se lee desde aquí, sin crear la oportunidad.
    expect(await screen.findByRole("button", { name: "Extraer pliego" })).toBeEnabled();
    expect(screen.queryByText(/Abrir la oportunidad/)).toBeNull();
  });
});
