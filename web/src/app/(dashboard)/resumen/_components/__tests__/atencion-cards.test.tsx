import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { conProveedores } from "@/test/proveedores";
import { crearQueryClientDePrueba } from "@/test/query-client";

const fetchWithAuth = vi.hoisted(() => vi.fn<(url: string) => Promise<unknown>>());
vi.mock("@/lib/api-client", () => ({ fetchWithAuth }));

// El ámbito vive en nuqs; aquí se fija ya resuelto. `mergeFiltersIntoPath` es la
// real: lo que se prueba es que los enlaces arrastran los chips activos.
const scope = vi.hoisted(() => ({ params: {} as Record<string, string>, qs: "" }));
vi.mock("@/lib/filters", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/filters")>();
  return {
    ...real,
    useFilterParams: () => scope.params,
    useScopedHref: () => (path: string) => real.mergeFiltersIntoPath(path, scope.qs),
  };
});

import { AtencionCards, ColaCierreHoy } from "../atencion-cards";

const HOY = { calientes: 12, vencen_48h: 37, nuevas_24h: 99, total_activas: 42100, importe_p75: 250000 };
const FECHA = /\d{4}-\d{2}-\d{2}/.source;

/** La tira y la cola leen la misma consulta: se montan juntas, como en la vista. */
function renderCards(
  hoy: Partial<Record<keyof typeof HOY, number | null>> = {},
  { conNovedades = true, overview }: { conNovedades?: boolean; overview?: object } = {},
) {
  const qc = crearQueryClientDePrueba();
  const sembrar = (clave: string[], ruta: string, datos: object) =>
    qc.setQueryData(["analytics", ...clave, `/api/v1/analytics/${ruta}`, { ...scope.params }], datos);
  sembrar(["resumen", "hoy"], "resumen/hoy", { ...HOY, ...hoy });
  if (overview) sembrar(["overview"], "overview", overview);
  if (conNovedades) {
    const novedades = { count: 8, sample: [], desde: "2026-09-29T08:15:00+00:00" };
    sembrar(["resumen", "novedades"], "resumen/novedades", novedades);
  }
  return render(
    <>
      <AtencionCards />
      <ColaCierreHoy />
    </>,
    { wrapper: conProveedores(qc) },
  );
}

const enlaceDe = (titulo: string) => screen.getByText(titulo).closest("a");
const hrefDe = (titulo: string) => enlaceDe(titulo)?.getAttribute("href") ?? "";
const peticionDeLaCola = () =>
  fetchWithAuth.mock.calls.map(([url]) => url).find((url) => url.includes("/licitaciones"));

/**
 * Deja en la cola un expediente por plazo, en horas. El medio minuto de holgura
 * cubre lo que tarda el montaje: las horas se redondean hacia abajo.
 */
function servirCola(horas: number[]) {
  const items = horas.map((h) => ({
    id_externo: `C${h}`,
    titulo: `Cierra en ${h}`,
    organo_contratacion: `Órgano ${h}`,
    fecha_limite: new Date(Date.now() + h * 3_600_000 + 30_000).toISOString(),
  }));
  fetchWithAuth.mockImplementation((url) =>
    url.includes("/api/v1/licitaciones") ? Promise.resolve({ items }) : new Promise(() => {}),
  );
}

describe("AtencionCards", () => {
  beforeEach(() => {
    fetchWithAuth.mockReset().mockImplementation(() => new Promise(() => {}));
    scope.params = {};
    scope.qs = "";
  });
  it("pinta las cifras del mercado de hoy, y la de la cola en su propio panel", () => {
    renderCards();
    expect(screen.getAllByText("37")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Cierran en 48 h" })).toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("42.100")).toBeInTheDocument();
    // «Nuevas» cuenta desde tu última visita, no las últimas 24 horas.
    expect(screen.getByText("8")).toBeInTheDocument();
    expect(screen.queryByText("99")).not.toBeInTheDocument();
    expect(screen.getByText(/^desde el /)).toBeInTheDocument();
  });

  it("«Activas» abre las abiertas del ámbito y se dibuja como parte de él", () => {
    renderCards({}, { overview: { total_licitaciones: 84200 } });
    expect(hrefDe("Activas")).toContain("solo_abiertas=true");
    expect(enlaceDe("Activas")).toHaveTextContent("50,0% del ámbito");
  });

  it("los destinos arrastran el ámbito activo junto a su propio recorte", () => {
    scope.qs = "?ccaa=Madrid&tecnologia=SAP";
    renderCards();
    for (const titulo of ["Ver la cola de cierre", "Grandes en plazo", "Nuevas", "Activas"]) {
      expect(hrefDe(titulo), titulo).toContain("ccaa=Madrid");
      expect(hrefDe(titulo), titulo).toContain("tecnologia=SAP");
    }
    expect(hrefDe("Nuevas")).toContain("fecha_desde=2026-09-29");
  });

  it("si no se puede comprobar la última visita, no inventa la cifra", () => {
    // La consulta queda pendiente: la tarjeta enseña su esqueleto, no un cero.
    renderCards({}, { conNovedades: false });
    expect(enlaceDe("Nuevas")?.textContent).not.toMatch(/\b0\b/);
  });

  it("la cola de cierre abre la ventana que cuenta, solo abiertas, y declara su universo", () => {
    renderCards();
    const href = hrefDe("Ver la cola de cierre");
    expect(href).toMatch(new RegExp(`cierre_desde=${FECHA}`));
    expect(href).toMatch(new RegExp(`cierre_hasta=${FECHA}`));
    expect(href).toContain("solo_abiertas=true");
    expect(screen.getByText(/^de [\d.]+ activas$/)).toBeInTheDocument();
  });

  it.each([
    ["", 250000],
    ["?tecnologia=SAP", 90000],
  ])("con el ámbito «%s», «Grandes en plazo» corta por su P75 (%i) y en plazo", (qs, p75) => {
    scope.qs = qs;
    renderCards({ importe_p75: p75 });
    const href = hrefDe("Grandes en plazo");
    expect(href).toContain(`importe_min=${p75}`);
    expect(href).toContain("solo_abiertas=true");
    expect(href).toMatch(new RegExp(`cierre_desde=${FECHA}`));
    expect(href).toContain(qs.slice(1));
    // El pie dice en cifra dónde empieza el 25 % de mayor importe.
    expect(screen.getByText(/^desde \d/)).toBeInTheDocument();
    expect(screen.queryByText(/Aprox\./)).not.toBeInTheDocument();
  });

  it("sin P75 —un ámbito sin importes— «Grandes en plazo» se declara aproximada", () => {
    renderCards({ importe_p75: null });
    expect(hrefDe("Grandes en plazo")).not.toContain("importe_min");
    expect(screen.getByText("Aprox.: sin importes")).toBeInTheDocument();
  });

  it("«Grandes en plazo» se dibuja como parte de las activas; sin activas no hay proporción", () => {
    const { unmount } = renderCards({ calientes: 1050, total_activas: 4200 });
    expect(enlaceDe("Grandes en plazo")).toHaveTextContent("25,0% de las activas");
    unmount();

    renderCards({ calientes: 0, total_activas: 0 });
    expect(screen.queryByText(/de las activas/)).not.toBeInTheDocument();
  });

  it("sin nada que vencer, la cola se resuelve en verde y no pide el desglose", () => {
    renderCards({ vencen_48h: 0 });
    expect(screen.getByText("Nada vence en las próximas 48 horas")).toBeInTheDocument();
    expect(peticionDeLaCola()).toBeUndefined();
  });

  it("con cola, pide el desglose de la misma ventana, solo abiertas y con el ámbito entero", () => {
    scope.params = { estado: "PUB", q: "sanidad", ccaa: "Madrid" };
    renderCards();
    const cola = peticionDeLaCola();
    // Por el cursor y sin COUNT(*): el recorte lo dice `has_more`.
    expect(cola).toContain("/api/v1/licitaciones/cursor?");
    expect(cola).not.toContain("with_total");
    expect(cola).toMatch(new RegExp(`cierre_desde=${FECHA}`));
    expect(cola).toMatch(new RegExp(`cierre_hasta=${FECHA}`));
    for (const filtro of ["solo_abiertas=true", "ccaa=Madrid", "estado=PUB", "q=sanidad"]) {
      expect(cola).toContain(filtro);
    }
  });

  it("de madrugada, la cola empieza en el día UTC, que es como se guarda la fecha", () => {
    // 00:30 del 15 en Madrid: lo que cierra a las 01:59 se guarda con fecha del 14.
    vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-07-14T22:30:00Z"));
    renderCards();
    expect(hrefDe("Ver la cola de cierre")).toContain("cierre_desde=2026-07-14&cierre_hasta=2026-07-17");
  });

  it("si lo que contaba ya cerró, lo dice en vez de dejar la lista vacía", async () => {
    servirCola([-1]);
    renderCards({ vencen_48h: 1 });
    expect(await screen.findByText("No queda ninguna abierta en la lista.")).toBeInTheDocument();
    expect(screen.queryByText("Cierra en -1")).not.toBeInTheDocument();
  });

  it("desglosa la cola en filas que abren su ficha, ordenadas por lo que queda y no por lo que llegó", async () => {
    servirCola([38, 9]);
    renderCards();

    // Dentro de la lista: el reloj de encima rotula su eje con «24 h» y «48 h».
    const lista = (await screen.findByText("Cierra en 9")).closest("ul")!;
    const horas = within(lista).getAllByText(/^\d+ h$/);
    expect(horas.map((n) => n.textContent)).toEqual(["9 h", "38 h"]);
    expect(hrefDe("Cierra en 9")).toContain("lic=C9");
    expect(screen.getByText("Órgano 9")).toBeInTheDocument();
  });

  it("llena con las más próximas el alto que le da la columna de al lado", async () => {
    // En escritorio la tarjeta se estira: 240 px, donde caben seis filas de 40.
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private readonly avisar: ResizeObserverCallback) {}
        observe() {
          this.avisar([{ contentRect: { height: 240 } } as ResizeObserverEntry], this as unknown as ResizeObserver);
        }
        unobserve() {}
        disconnect() {}
      },
    );
    servirCola([2, 5, 9, 14, 20, 27, 33, 41]);
    renderCards();

    const lista = (await screen.findByText("Cierra en 2")).closest("ul")!;
    expect(within(lista).getAllByRole("link")).toHaveLength(6);
    expect(within(lista).queryByText("Cierra en 33")).not.toBeInTheDocument();
  });
});
