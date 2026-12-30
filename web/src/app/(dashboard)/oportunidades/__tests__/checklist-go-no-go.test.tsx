/**
 * El contraste ficha × capacidad, la primera vista de la oportunidad (D54, CU-06).
 *
 * El motor y su golden están probados en Python; esto fija que la pantalla no
 * ablanda sus reglas: qué dice de un «desconocido», de un «cumple» sin cita y
 * de la versión de ficha sobre la que habla.
 */
import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";

const fetchWithAuth = vi.hoisted(() => vi.fn());
// `use-tender-fact-sheet` importa además `apiMutate` y `ApiError`: el doble
// tiene que exportarlos aunque aquí no se ejerciten.
vi.mock("@/lib/api-client", () => ({
  fetchWithAuth,
  apiMutate: vi.fn(),
  ApiError: class ApiError extends Error {},
}));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
}));

import { ChecklistGoNoGo } from "@/components/pursuits/checklist-go-no-go";
import type { GoNoGoChecklist } from "@/hooks/use-pursuit-checklist";

type Familia = NonNullable<GoNoGoChecklist["familias"]>[number];
type Item = NonNullable<Familia["items"]>[number];

/** Una familia con un solo requisito, que le da su veredicto y su fuente. */
function familia(
  clave: Familia["familia"],
  etiqueta: string,
  item: Pick<Item, "requisito" | "veredicto" | "motivo"> & Partial<Item>,
): Familia {
  const completo = { familia: clave, evidencia: [], dato_organizacion: null, fuente: "pliego", ...item } as Item;
  const { veredicto, fuente } = completo;
  return { familia: clave, etiqueta, veredicto, sin_hechos: false, fuente, items: [completo] };
}

const cita = (page_number: number, quote: string) => ({ documento_id: 11, page_number, quote, ocr: false });

const CERTIFICACIONES = familia("certifications", "Certificaciones", {
  requisito: "ISO 27001",
  veredicto: "cumple",
  motivo: "La organización declara «ISO 27001» (vigente hasta 2027-01-01).",
  evidencia: [cita(4, "certificado ISO 27001 en vigor")],
  dato_organizacion: "ISO 27001",
});
const ECONOMICA = familia("economic_solvency", "Solvencia económica", {
  requisito: "Volumen anual de negocio de 1.200.000 €",
  veredicto: "desconocido",
  motivo: "La organización no ha declarado su facturación anual.",
  evidencia: [cita(9, "volumen anual de negocio de 1.200.000 €")],
});
const TECNICA = familia("technical_solvency", "Solvencia técnica", {
  requisito: "Contratos similares por importe superior a 800.000 €",
  veredicto: "no_cumple",
  motivo: "La mejor referencia declarada no llega al umbral de 800.000 €.",
  evidencia: [cita(10, "contratos similares por importe superior a 800.000 €")],
  dato_organizacion: "Ayuntamiento de Madrid (2025), 400.000 €",
});
// El caso defensivo: el backend no emite `cumple` sin cita, y si algún día lo
// hiciera la pantalla no puede pintarlo como cumplido.
const EQUIPO = familia("team_requirements", "Equipo requerido", {
  requisito: "Jefe de proyecto",
  veredicto: "cumple",
  motivo: "La plantilla declarada cubre el perfil.",
  dato_organizacion: "Jefe de proyecto: 2 persona(s), 6 años",
});
const FAMILIAS = [CERTIFICACIONES, ECONOMICA, TECNICA, EQUIPO];

function checklist(overrides: Partial<GoNoGoChecklist> = {}): GoNoGoChecklist {
  return {
    licitacion_id: "LIC-1",
    organization_id: 7,
    ficha_estado: "extracted",
    extraction_version: "v3",
    ficha_actualizada: "2026-09-01T10:00:00Z",
    familias: FAMILIAS,
    total_requisitos: 4,
    cumple: 2,
    no_cumple: 1,
    desconocido: 1,
    requisitos_extraidos: 4,
    desconocido_extraidos: 1,
    usa_condiciones_oficiales: false,
    ...overrides,
  };
}

const SIN_FICHA = { ficha_estado: null, extraction_version: null, ficha_actualizada: null };

/** El aviso que manda el backend por cada familia de la que no se sacó nada. */
const sinHechos = ({ familia: clave, etiqueta }: Familia): Familia => ({
  ...familia(clave, etiqueta, {
    requisito: etiqueta,
    veredicto: "desconocido",
    motivo: `La ficha del pliego no extrajo ningún requisito de «${etiqueta}».`,
  }),
  sin_hechos: true,
});
const PLIEGO_VACIO = checklist({
  familias: FAMILIAS.map(sinHechos),
  cumple: 0,
  no_cumple: 0,
  desconocido: 4,
  requisitos_extraidos: 0,
  desconocido_extraidos: 0,
});

function pintar(datos = checklist(), onAbrirPliego?: () => void, leyendo = false) {
  const documento = { id: 11, filename: "pliego-administrativo.pdf", tipo: "PCAP", uri: "/docs/pcap.pdf" };
  fetchWithAuth.mockImplementation(async (url: string) => {
    if (url.includes("/checklist")) return datos;
    if (url.endsWith("/ficha-pliego/estado")) return { running: leyendo };
    return url.includes("/documentos") ? { items: [documento] } : {};
  });
  render(<ChecklistGoNoGo pursuitId={3} licitacionId="LIC-1" onAbrirPliego={onAbrirPliego} />, {
    wrapper: conProveedores(),
  });
}

describe("checklist go/no-go", () => {
  it("enseña las cuatro familias con el veredicto y el recuento del backend, sobre qué ficha y sin decidir", async () => {
    pintar();

    for (const { etiqueta } of FAMILIAS) expect(await screen.findByText(etiqueta)).toBeInTheDocument();
    expect(fetchWithAuth).toHaveBeenCalledWith("/api/v1/pursuits/3/checklist?organization_id=7");
    expect(screen.getByRole("region", { name: "Checklist go/no-go" })).toHaveAttribute("id", "ficha-requisitos");
    expect(screen.getAllByText("No cumple").length).toBeGreaterThan(0);
    expect(screen.getByText(/De 4 requisitos extraídos del pliego/)).toBeInTheDocument();
    expect(screen.getByText(/extractor v3/)).toBeInTheDocument();
    expect(screen.getByText(/ficha del/)).toBeInTheDocument();
    // El checklist va primero en la ficha: la decisión queda debajo.
    expect(screen.getByText(/Esto no decide el Go\/No-Go: lo propone/)).toBeInTheDocument();
    expect(screen.getByText(/«Decisión del\s+comité», más abajo/)).toBeInTheDocument();
  });

  it("cita el pliego con el documento y la página, a un clic del veredicto", async () => {
    pintar();

    // Las citas van plegadas en su `<details>`: `hidden: true` las incluye.
    expect(await screen.findByText(/«certificado ISO 27001 en vigor»/)).toBeInTheDocument();
    expect(
      await screen.findByRole("link", { name: /pliego-administrativo\.pdf · página 4/, hidden: true }),
    ).toHaveAttribute("href", "/docs/pcap.pdf#page=4");
  });

  it("un «desconocido» dice por qué y, si el hueco es nuestro, dónde se rellena", async () => {
    pintar();

    // Visible sin un clic: el motivo es lo que hace accionable un «desconocido».
    expect(await screen.findByText("La organización no ha declarado su facturación anual.")).toBeVisible();
    // Solo el requisito sin dato propio ofrece el enlace, y directo a su panel.
    const enlaces = screen.getAllByRole("link", { name: /Completar la capacidad de tu organización/ });
    expect(enlaces).toHaveLength(1);
    expect(enlaces[0]).toHaveAttribute("href", "/equipo?tab=organizacion#capacidad");
  });

  it("no pinta como cumplido un requisito que llega sin cita del pliego", async () => {
    pintar();

    const cabecera = (await screen.findByText("Equipo requerido")).closest("summary");
    expect(cabecera).toHaveTextContent("Desconocido");
    expect(cabecera).not.toHaveTextContent("Cumple");
    expect(screen.getByText(/sin ninguna cita del pliego que lo respalde/)).toBeInTheDocument();
  });

  it("sin ficha del pliego no hay veredicto: lo dice y no inventa familias", async () => {
    pintar(checklist({ ...SIN_FICHA, familias: [], requisitos_extraidos: 0 }));

    expect(await screen.findByText(/Todavía no hay ficha del pliego extraída/)).toBeInTheDocument();
    expect(screen.queryByText("Certificaciones")).not.toBeInTheDocument();
    expect(screen.getByText(/sin versión de ficha declarada/)).toBeInTheDocument();
  });

  it("mientras se lee el pliego lo dice, en vez de pedir que se lance", async () => {
    // Abrir la oportunidad ya encola la lectura: el aviso mandaba lanzarla otra vez.
    pintar(checklist({ ...SIN_FICHA, familias: [], requisitos_extraidos: 0 }), undefined, true);

    expect(await screen.findByText("Extrayendo la ficha del pliego…")).toBeInTheDocument();
    expect(screen.queryByText(/La extracción se lanza desde/)).not.toBeInTheDocument();
  });
});

describe("checklist go/no-go — familias de las que la ficha no sacó nada", () => {
  it("sin ningún requisito extraído lo dice en una línea: ni cuatro tarjetas ni el perfil", async () => {
    pintar(PLIEGO_VACIO);

    expect(
      await screen.findByText(
        /no extrajo ningún requisito de «Certificaciones», «Solvencia económica», «Solvencia técnica» ni «Equipo requerido»/,
      ),
    ).toBeInTheDocument();
    // Los cuatro avisos del backend no son requisitos: ni recuento ni tarjetas.
    expect(screen.queryByText(/requisitos extraídos del pliego:/)).not.toBeInTheDocument();
    expect(screen.queryAllByRole("group")).toHaveLength(0);
    // Completar el perfil no arregla un pliego vacío: el enlace no se ofrece.
    expect(screen.queryByRole("link", { name: /Completar la capacidad de tu organización/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Esto no decide el Go\/No-Go/)).not.toBeInTheDocument();
  });

  it("con parte extraída, las familias vacías van en una línea aparte", async () => {
    pintar(checklist({ familias: [sinHechos(CERTIFICACIONES), ECONOMICA, TECNICA, EQUIPO], requisitos_extraidos: 3 }));

    expect(await screen.findByText(/De 3 requisitos extraídos del pliego/)).toBeInTheDocument();
    expect(screen.getByText("Sin requisitos extraídos del pliego: «Certificaciones».")).toBeInTheDocument();
    // La familia vacía no tiene tarjeta: su etiqueta solo sale en esa línea.
    expect(screen.queryByText("Certificaciones", { selector: "summary span" })).not.toBeInTheDocument();
    expect(screen.getByText("Solvencia económica", { selector: "summary span" })).toBeInTheDocument();
  });

  it("lleva a la pestaña Pliego cuando la ficha puede dar a dónde ir", async () => {
    const onAbrirPliego = vi.fn();
    pintar(PLIEGO_VACIO, onAbrirPliego);

    fireEvent.click(await screen.findByRole("button", { name: "Abrir la pestaña «Pliego»" }));
    expect(onAbrirPliego).toHaveBeenCalledTimes(1);
  });
});

describe("checklist go/no-go — solvencia de la publicación oficial", () => {
  it.each([
    ["placsp", "PLACSP"],
    ["pscp", "PSCP"],
  ] as const)("contrasta sin ficha del pliego, y su «cumple» sin cita (%s) no se degrada", async (fuente, nombre) => {
    const oficial = familia("economic_solvency", "Solvencia económica", {
      requisito: "Volumen anual de negocios",
      veredicto: "cumple",
      motivo: "El mejor ejercicio declarado alcanza el umbral que fija la publicación oficial.",
      dato_organizacion: "1.200.000 € en 2025",
      fuente,
    });
    pintar(
      checklist({
        ...SIN_FICHA,
        usa_condiciones_oficiales: true,
        condiciones_actualizadas: "2026-10-12T10:00:00Z",
        familias: [sinHechos(CERTIFICACIONES), oficial, sinHechos(TECNICA), sinHechos(EQUIPO)],
        cumple: 1,
        no_cumple: 0,
        desconocido: 3,
        requisitos_extraidos: 1,
        desconocido_extraidos: 0,
      }),
    );

    expect(await screen.findByText("Volumen anual de negocios")).toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay ficha del pliego extraída/)).not.toBeInTheDocument();
    expect(screen.getByText(/De 1 requisito contrastado/)).toBeInTheDocument();
    expect(screen.getByText(/publicación oficial del/)).toBeInTheDocument();
    expect(screen.getByText(/Esto no decide el Go\/No-Go: lo propone/)).toBeInTheDocument();

    const cabecera = screen.getByText("Solvencia económica").closest("summary");
    expect(cabecera).toHaveTextContent("Cumple");
    expect(cabecera).toHaveTextContent(`Publicación oficial (${nombre})`);
    expect(screen.queryByText(/sin ninguna cita del pliego que lo respalde/)).not.toBeInTheDocument();
    expect(screen.getByText(`Requisito de la publicación oficial en ${nombre}`, { exact: false })).toBeInTheDocument();
  });
});
