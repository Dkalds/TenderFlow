import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, within } from "@testing-library/react";

/**
 * Las cifras salen de `GET /pursuits/cartera/resumen` y no de sumar las filas: el
 * fixture los hace incompatibles a propósito, porque un total sumado en cliente
 * solo se distingue del bueno cuando no coinciden (ADR-014).
 */

vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams() }));
// El visor real pide la página a la API; aquí basta con saber cuál abre.
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: ({ licitacionId, cita }: { licitacionId: string; cita: { page_number: number } | null }) =>
    cita ? (
      <p>
        {licitacionId} p. {cita.page_number}
      </p>
    ) : null,
}));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));

const { toastSuccess, mutate, servidor } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  mutate: vi.fn(),
  servidor: {
    cartera: {} as Record<string, unknown>,
    resumen: {} as { data?: Record<string, number>; isPending?: boolean; failureCount?: number; refetch?: () => void },
    eventos: { data: [] as object[] | undefined, isPending: false, error: null },
    eventosPedidos: [] as (number | null)[],
  },
}));
vi.mock("@/lib/toast", () => ({ toast: { success: toastSuccess, error: vi.fn() } }));
vi.mock("@/lib/utils", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/utils")>()),
  diaISO: () => "2026-08-15",
}));

const contratos = [
  {
    id: 12,
    organization_id: 1,
    pursuit_id: 8,
    licitacion_id: "LIC-OTRO",
    titulo: "Soporte Oracle",
    organo_contratacion: "Diputación",
    tecnologia: "Oracle",
    prorrogas_aplicadas: 0,
    renovacion_pursuit_id: 99,
  },
  {
    id: 11,
    organization_id: 1,
    pursuit_id: 7,
    licitacion_id: "LIC-VIGENTE",
    titulo: "Mantenimiento SAP",
    organo_contratacion: "Ayuntamiento",
    tecnologia: "SAP",
    cpv: null,
    fecha_inicio: "2025-01-01",
    fecha_fin_efectiva: "2027-01-01",
    fecha_fin_origen: "publicada",
    importe_adjudicado: 100000,
    prorrogas_aplicadas: 0,
    renovacion_pursuit_id: null,
    meses_restantes: 4,
    relicitacion_preparar: "2026-04-01",
    relicitacion_desde: "2026-07-01",
    relicitacion_central: "2026-08-20",
    relicitacion_hasta: "2026-10-01",
    relicitacion_grupo: "ninguna",
    relicitacion_n: 156,
  },
];

vi.mock("@/hooks/use-cartera", () => ({
  useCartera: () => servidor.cartera,
  useCarteraResumen: () => servidor.resumen,
  useCarteraEventos: (carteraId: number | null) => {
    servidor.eventosPedidos.push(carteraId);
    return servidor.eventos;
  },
  usePrepararRenovacion: () => ({ mutate, isPending: false, error: null }),
}));
vi.mock("@/hooks/use-obligaciones", () => ({
  useObligaciones: () => ({ data: { vigentes: [], propuestas: [] }, isPending: false, error: null }),
}));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useRolActivo: () => "member",
  usePuedeEscribir: () => true,
}));

import { TooltipProvider } from "@/components/ui/tooltip";
import { formatCompactCurrency } from "@/lib/utils";
import { conPantalla } from "@/test/pantalla";
import CarteraView from "../_components/cartera-view";

const pintar = () => render(<CarteraView />, { wrapper: TooltipProvider });
const lista = () => within(screen.getByRole("list", { name: "Contratos por fecha de fin" }));
const fila = (organo: string) => lista().getByRole("button", { name: new RegExp(organo) });
const ficha = () => within(screen.getByRole("region", { name: "Contrato elegido" }));
/** El ICU de cada sistema espacia distinto la notación compacta; se normaliza como Testing Library el DOM. */
const euros = (importe: number) => formatCompactCurrency(importe).replace(/\s+/g, " ");

beforeEach(() => {
  conPantalla(1440);
  servidor.cartera = { data: contratos, isPending: false, error: null, refetch: vi.fn() };
  servidor.resumen = {
    data: {
      organization_id: 1,
      contratos_vivos: 7,
      importe_en_ejecucion_eur: 4_200_000,
      vencen_6_meses: 3,
      vencen_6_meses_importe_eur: 900_000,
      sin_renovacion_preparada: 2,
    },
    isPending: false,
  };
  servidor.eventos = { data: [], isPending: false, error: null };
  servidor.eventosPedidos = [];
});

describe("Contratos · cabecera", () => {
  it("las cifras vienen del resumen del servidor, no de las dos filas", () => {
    pintar();
    // Sumando las filas saldrían 2 contratos y 100 mil €.
    expect(screen.getByText("7 contratos vivos.")).toBeInTheDocument();
    expect(screen.getByText(euros(4_200_000))).toBeInTheDocument();
    expect(screen.getByText("terminan antes de 6 meses").parentElement).toHaveTextContent("3");
    expect(screen.getByText("2 sin renovación preparada")).toBeInTheDocument();
  });

  it("mientras el resumen no ha llegado enseña esqueleto, no ceros", () => {
    servidor.resumen = { data: undefined, isPending: true };
    const { container } = pintar();
    expect(screen.queryByText(/contratos? vivos?/)).not.toBeInTheDocument();
    expect(container.querySelector(".tf-shimmer")).not.toBeNull();
  });

  it("sin el resumen no inventa cuántos hay, y los contratos siguen sin esperar a los reintentos", () => {
    const refetch = vi.fn();
    servidor.resumen = { data: undefined, isPending: true, failureCount: 1, refetch };
    pintar();
    expect(screen.getByText("Contratos en ejecución.")).toBeInTheDocument();
    expect(lista().getAllByRole("listitem")).toHaveLength(2);
    expect(screen.getByRole("alert")).toHaveTextContent("No se pudieron cargar las cifras");
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(refetch).toHaveBeenCalled();
  });

  it("sin contratos dice cuándo habrá, y si falla deja reintentar", () => {
    servidor.cartera = { ...servidor.cartera, data: [] };
    pintar();
    expect(screen.getByText("Todavía no hay contratos")).toBeInTheDocument();

    const refetch = vi.fn();
    servidor.cartera = { data: undefined, isPending: false, error: new Error("caída"), refetch };
    pintar();
    expect(screen.getByText("No se pudieron cargar los contratos")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("Contratos · elegido", () => {
  it("abre por el que acaba antes, con sus fechas y su cronología", () => {
    servidor.eventos.data = [
      { fecha: "2025-01-15", tipo: "formalizacion", descripcion: "Contrato formalizado", importe_delta_eur: null },
      { fecha: "2026-03-01", tipo: "modificacion", descripcion: "Ampliación de alcance", importe_delta_eur: 12000 },
    ];
    pintar();

    expect(fila("Ayuntamiento")).toHaveAttribute("aria-pressed", "true");
    expect(servidor.eventosPedidos.at(-1)).toBe(11);
    expect(ficha().getByRole("heading", { name: "Ayuntamiento" })).toBeInTheDocument();
    expect(ficha().getByRole("link", { name: "Mantenimiento SAP" })).toHaveAttribute("href", "/oportunidades/7");
    const vida = within(ficha().getByRole("list", { name: "Vida del contrato" }));
    expect(vida.getAllByRole("listitem").map((paso) => paso.textContent)).toEqual([
      expect.stringContaining("1 ene 2025"),
      expect.stringContaining("Se espera ya, hasta oct 2026"),
      expect.stringContaining("1 ene 2027"),
    ]);
    for (const evento of ["Contrato formalizado", "Ampliación de alcance", /\+12 mil €/]) {
      expect(ficha().getByText(evento)).toBeInTheDocument();
    }
    expect(ficha().getByText(/es una estimación\. No le queda prórroga prevista\. De 156 contratos/)).toBeVisible();
  });

  const conConcurso = (datos: object) => {
    servidor.cartera = { ...servidor.cartera, data: [{ ...contratos[1], ...datos }] };
    pintar();
    return within(ficha().getByRole("list", { name: "Vida del contrato" }))
      .getAllByRole("listitem")
      .map((paso) => paso.textContent);
  };

  it("con prórroga el nuevo concurso va detrás del fin, con su margen", () => {
    expect(
      conConcurso({
        relicitacion_preparar: "2027-02-01",
        relicitacion_desde: "2027-05-01",
        relicitacion_central: "2027-10-15",
        relicitacion_hasta: "2028-03-01",
      }),
    ).toEqual([
      expect.stringContaining("Empezó"),
      expect.stringMatching(/^Termina.*1 ene 2027/),
      expect.stringMatching(/^Nuevo concurso.*hacia oct 2027.*entre may 2027 y mar 2028/),
    ]);
    expect(fila("Ayuntamiento")).toHaveTextContent("Concurso hacia oct 2027");
  });

  it("si ya ha salido lleva a él, y la renovación se prepara con su expediente puesto", () => {
    const pasos = conConcurso({
      relicitacion_desde: null,
      relicitacion_central: null,
      relicitacion_hasta: null,
      relicitacion_grupo: null,
      relicitacion_n: null,
      relicitacion_licitacion_id: "LIC-BIS",
      relicitacion_limite: "2026-09-10",
    });
    expect(pasos[1]).toContain("Ya ha salido: ver el concurso");
    expect(pasos[1]).toContain("Cierra el 10 sept 2026");
    expect(ficha().queryByText(/es una estimación/)).toBeNull();
    fireEvent.click(ficha().getByRole("button", { name: "Preparar renovación" }));
    expect(screen.getByLabelText("Expediente de la relicitación")).toHaveValue("LIC-BIS");
  });

  it.each([
    ["en vigor no se sabe si ha empezado", null, null, "InicioSin fecha"],
    ["ya terminado, empezó", null, "2025-12-31", "EmpezóSin fecha"],
    ["con su fecha por llegar", "2099-01-01", null, "Empieza1 ene 2099"],
  ])("el inicio del contrato: %s", (_caso, fecha_inicio, fecha_fin_efectiva, dicho) => {
    servidor.cartera = { ...servidor.cartera, data: [{ ...contratos[1], fecha_inicio, fecha_fin_efectiva }] };
    pintar();
    const vida = within(ficha().getByRole("list", { name: "Vida del contrato" }));
    expect(vida.getAllByRole("listitem")[0]).toHaveTextContent(dicho);
  });

  it("al elegir otro cambia la ficha, y lo que no se sabe se dice", () => {
    pintar();
    fireEvent.click(fila("Diputación"));
    expect(fila("Diputación")).toHaveAttribute("aria-pressed", "true");
    expect(servidor.eventosPedidos.at(-1)).toBe(12);
    expect(ficha().getByRole("heading", { name: "Diputación" })).toBeInTheDocument();
    expect(ficha().getByText("Sin importe adjudicado")).toBeInTheDocument();
    expect(ficha().getAllByText("Sin fecha de fin").length).toBeGreaterThan(0);
  });

  it("en móvil la ficha se abre dentro de su contrato y se cierra con el mismo botón", () => {
    conPantalla(390);
    pintar();
    expect(fila("Ayuntamiento")).toHaveAttribute("aria-expanded", "true");
    expect(lista().getByRole("link", { name: "Mantenimiento SAP" })).toBeInTheDocument();
    fireEvent.click(fila("Ayuntamiento"));
    expect(fila("Ayuntamiento")).toHaveAttribute("aria-expanded", "false");
    expect(lista().queryByRole("link", { name: "Mantenimiento SAP" })).not.toBeInTheDocument();
  });

  it("dice que la cronología está cargando y que está vacía, en vez de callar", () => {
    servidor.eventos = { data: undefined, isPending: true, error: null };
    const { rerender } = pintar();
    expect(
      screen.getByRole("status", { name: "Cargando la cronología del contrato", hidden: true }),
    ).toBeInTheDocument();

    servidor.eventos = { data: [], isPending: false, error: null };
    rerender(<CarteraView />);
    expect(screen.getByText("Sin eventos registrados desde la adjudicación.")).toBeInTheDocument();
  });

  it("con más de ocho enseña los que acaban antes y el resto a petición", () => {
    const muchos = Array.from({ length: 10 }, (_, i) => ({ ...contratos[1], id: i + 1, pursuit_id: i + 1 }));
    servidor.cartera = { ...servidor.cartera, data: muchos };
    pintar();
    expect(lista().getAllByRole("listitem")).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "Ver los 10 contratos" }));
    expect(lista().getAllByRole("listitem")).toHaveLength(10);
  });
});

describe("Contratos · preaviso de prórroga (CU-58)", () => {
  const preaviso = {
    fecha_limite: "2026-11-01",
    meses: 2,
    origen: "ley",
    pasado: false,
    explicacion: "Si para entonces no te han avisado, no te obliga.",
    salvedades: ["Tampoco te obliga si el órgano lleva más de seis meses de retraso en pagarte."],
    base_legal: "art. 29.2 LCSP",
    prorroga: "Prorrogable por un año más",
    cita: { documento_id: 4, page_number: 12, quote: "Prorrogable por un año más" },
    // Una republicación lee el pliego del anuncio original.
    expediente_pliego: "LIC-PLIEGO",
  };
  const conPreaviso = (cambios = {}) => {
    servidor.cartera.data = contratos.map((contrato) =>
      contrato.id === 11 ? { ...contrato, preaviso_prorroga: { ...preaviso, ...cambios } } : contrato,
    );
    pintar();
  };

  it("dice hasta cuándo pueden avisarte, qué significa y de dónde sale", () => {
    conPreaviso();
    const bloque = within(ficha().getByRole("region", { name: "Preaviso de prórroga: hasta el 1 nov 2026" }));
    expect(bloque.getByText(preaviso.explicacion)).toBeInTheDocument();
    expect(bloque.getByText(/los que pide la ley \(art\. 29\.2 LCSP\)/)).toBeInTheDocument();
    expect(bloque.getByText(/«Prorrogable por un año más»/)).toBeInTheDocument();
    expect(bloque.getByText(preaviso.salvedades[0]!)).toBeInTheDocument();
    fireEvent.click(bloque.getByRole("button", { name: /Ver la cita de la prórroga.*página 12/ }));
    expect(bloque.getByText("LIC-PLIEGO p. 12")).toBeInTheDocument();
  });

  it("pasada la fecha lo dice; y del anuncio no hay página que abrir", () => {
    conPreaviso({ pasado: true, cita: null, origen: "pliego", meses: 3 });
    const bloque = within(ficha().getByRole("region", { name: "Preaviso de prórroga: acabó el 1 nov 2026" }));
    expect(bloque.getByText(/Son 3 meses antes del fin del contrato, los que pide el pliego/)).toBeInTheDocument();
    expect(bloque.getByText(/El anuncio prevé la prórroga/)).toBeInTheDocument();
    expect(bloque.queryByRole("button")).not.toBeInTheDocument();
  });

  it("si no consta la prórroga o la fecha de fin, no hay bloque", () => {
    pintar();
    expect(ficha().queryByText(/avisar/)).not.toBeInTheDocument();
  });
});

describe("Contratos · preparar renovación", () => {
  it("solo ofrece el botón donde no hay renovación; la que existe se enlaza", () => {
    pintar();
    expect(ficha().getByRole("button", { name: "Preparar renovación" })).toBeInTheDocument();

    fireEvent.click(fila("Diputación"));
    expect(ficha().queryByRole("button", { name: "Preparar renovación" })).not.toBeInTheDocument();
    expect(ficha().getByRole("link", { name: "Ver su renovación" })).toHaveAttribute("href", "/oportunidades/99");
  });

  it("pide el expediente de la relicitación y rechaza el vigente", () => {
    pintar();
    fireEvent.click(screen.getByRole("button", { name: "Preparar renovación" }));

    const campo = screen.getByLabelText("Expediente de la relicitación");
    const crear = screen.getByRole("button", { name: "Crear oportunidad" });
    expect(crear).toBeDisabled();

    fireEvent.change(campo, { target: { value: "LIC-VIGENTE" } });
    expect(screen.getByText(/Ese es el expediente del contrato vigente/)).toBeInTheDocument();
    expect(crear).toBeDisabled();

    fireEvent.change(campo, { target: { value: " LIC-NUEVA " } });
    fireEvent.click(crear);
    expect(mutate).toHaveBeenCalledWith(
      { carteraId: 11, licitacionId: "LIC-NUEVA" },
      expect.objectContaining({ onSuccess: expect.any(Function) }),
    );

    mutate.mock.calls[0][1].onSuccess({ cartera_id: 11, renovacion_pursuit_id: 50, creada: false });
    expect(toastSuccess).toHaveBeenCalledWith("Este contrato ya tenía su oportunidad de renovación");
  });
});
