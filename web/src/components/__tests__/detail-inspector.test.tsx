/**
 * El inspector de /detalle: lo que decide si mirar una licitación va arriba,
 * sin pestañas, y el resto se reparte en cinco. La de IA se fue en 2026-10:
 * «Preguntar a la IA» abre el asistente único con este expediente. Requisitos
 * llegó el mismo mes, con lo que antes vivía al fondo de Pliegos.
 *
 * Se fija lo que motivó el rediseño: la fecha límite y el órgano estaban por
 * debajo de cinco bloques de la pestaña Resumen, y la cabecera solo enseñaba
 * el importe.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { LicitacionDetail } from "@/lib/licitacion-detail";

const { fetchWithAuth, acciones } = vi.hoisted(() => ({
  fetchWithAuth: vi.fn(),
  acciones: {
    dossier: { generando: false, descargar: vi.fn() },
    pliego: { extrayendo: false, disponible: true, extraer: vi.fn() },
  },
}));

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
}));
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => 7,
  organizacionResuelta: () => true,
}));
// El seguimiento tiene su propio test (`seguir-boton`); aquí solo importa que
// esté entre las acciones.
vi.mock("@/components/seguir-boton", () => ({
  SeguirBoton: () => (
    <button type="button" aria-pressed={false}>
      Seguir
    </button>
  ),
}));
// Abrir la oportunidad y el dossier tienen su propio test (`ficha-oportunidad`).
vi.mock("@/components/ficha/ficha-oportunidad", () => ({
  OportunidadBoton: () => <button type="button">Abrir oportunidad</button>,
  DossierBoton: () => <button type="button">Dossier PDF</button>,
  ExtraerPliegoBoton: () => <button type="button">Extraer pliego</button>,
  useDossier: () => acciones.dossier,
  useExtraerPliego: () => acciones.pliego,
}));

import { DetailInspector } from "@/components/detail-inspector";
import { ApiError } from "@/lib/api-client";
import { useAsistente } from "@/lib/asistente-store";

const DIA = 86_400_000;

function licitacion(extra: Partial<LicitacionDetail> = {}): LicitacionDetail {
  return {
    id_externo: "PLACSP-1",
    titulo: "Mantenimiento de la plataforma de tramitación",
    organo_contratacion: "Dirección General de Sistemas",
    importe: 1_248_000,
    estado: "PUB",
    fecha_publicacion: "2026-09-22",
    ccaa: "Andalucía",
    cpv: "72267000",
    url: "https://contrataciondelestado.es/x",
    fuente: "placsp",
    tecnologia: "Administración electrónica",
    tipo_contrato: null,
    provincia: "Sevilla",
    // Relativa al reloj: `plazoVisual` cuenta los días desde ahora.
    fecha_limite: new Date(Date.now() + 8 * DIA).toISOString(),
    fecha_inicio: "2027-01-01",
    fecha_fin: "2028-12-31",
    descripcion: "Soporte de segundo nivel.",
    score: 78.4,
    band: "Caliente",
    score_desglose: { importe: 82, plazo: 64 },
    risk_flags: ["organo_anula_frecuente"],
    ...extra,
  };
}

function responder(url: string): Promise<unknown> {
  if (url.includes("/prediccion-baja")) {
    return Promise.resolve({
      licitacion_id: "PLACSP-1",
      p10: 0.061,
      p50: 0.124,
      p90: 0.198,
      serving: "modelo",
      model_version: "3",
    });
  }
  if (url.includes("/competencia-esperada")) {
    return Promise.resolve({
      licitacion_id: "PLACSP-1",
      calculado_en: "2026-10-04",
      ofertas: { ventana_meses: 24, estimacion: 4 },
      incumbente: null,
      rivales: { items: [] },
    });
  }
  if (url.includes("/marco")) {
    return Promise.resolve({
      licitacion_id: "PLACSP-1",
      sistema: "basado_marco",
      identidad_conocida: true,
      marco: null,
      marco_referencia: "TED 601173-2023",
    });
  }
  if (url.includes("/resoluciones")) return Promise.resolve({ items: [] });
  if (url.includes("/ficha-pliego")) return Promise.reject(new ApiError(404, "sin ficha"));
  if (url.includes("/condiciones-oficiales")) {
    return Promise.resolve({
      licitacion_id: "PLACSP-1",
      fuente: "placsp",
      url_publicacion: null,
      actualizado: "2026-10-27",
      ambitos: [
        {
          lote_numero: null,
          lote_titulo: null,
          criterios: [
            {
              orden: 1,
              padre_orden: null,
              descripcion: "Oferta económica",
              peso: 80,
              peso_pct: 80,
              es_precio: true,
              tipo_codigo: "OBJ",
              subtipo_codigo: "1",
              nota: null,
            },
            {
              orden: 2,
              padre_orden: null,
              descripcion: "Otros criterios automáticos",
              peso: 20,
              peso_pct: 20,
              es_precio: false,
              tipo_codigo: "OBJ",
              subtipo_codigo: "2",
              nota: "Acuerdos de nivel de servicio (ANS)",
            },
          ],
          garantias: [],
          solvencia: [
            {
              orden: 1,
              clase: "tecnica",
              tipo_codigo: "OSR-COMPTASK",
              descripcion: "Relación de los principales servicios realizados",
              umbral_importe: null,
              moneda: null,
            },
          ],
        },
      ],
    });
  }
  // El resto de bloques se quedan cargando: no son lo que se mira aquí.
  return new Promise(() => {});
}

function pintar(props: { onExpandir?: () => void } = {}, extra?: Partial<LicitacionDetail>) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <TooltipProvider>
        <DetailInspector licitacion={licitacion(extra)} onClose={() => {}} {...props} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  fetchWithAuth.mockImplementation((url: string) => responder(url));
});

afterEach(() => {
  cleanup();
  fetchWithAuth.mockReset();
  Object.assign(acciones.dossier, { generando: false });
  Object.assign(acciones.pliego, { extrayendo: false, disponible: true });
});

describe("DetailInspector", () => {
  it("pone el órgano, el lugar y la fecha límite en la cabecera", () => {
    pintar();
    const ficha = screen.getByRole("complementary", { name: "Ficha de la licitación" });
    expect(within(ficha).getByRole("heading", { name: /Mantenimiento de la plataforma/ })).toBeInTheDocument();
    expect(within(ficha).getByText("Dirección General de Sistemas")).toBeInTheDocument();
    expect(within(ficha).getByText("Sevilla, Andalucía")).toBeInTheDocument();
    expect(within(ficha).getByText("Fecha límite")).toBeInTheDocument();
    expect(within(ficha).getByText("8 d para cierre")).toBeInTheDocument();
    expect(within(ficha).getByText("Ejecución de 24 meses")).toBeInTheDocument();
    expect(within(ficha).getByText("78,4")).toBeInTheDocument();
    expect(within(ficha).getByText("Órgano que anula a menudo")).toBeInTheDocument();
  });

  it("pone la puntuación en su cota junto al título y la cifra exacta en el desglose", () => {
    pintar();
    const cota = screen.getByText("Puntuación", { selector: ".sr-only" }).parentElement!;
    expect(cota).toHaveTextContent("Puntuación78Caliente");
    const desglose = screen.getByRole("region", { name: "Desglose de la puntuación" });
    expect(desglose).toHaveTextContent("78,4 sobre 100");
  });

  it("guarda lo menos frecuente en «Más acciones»", async () => {
    pintar();
    expect(screen.getByRole("button", { name: "Abrir oportunidad" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Seguir" })).toBeInTheDocument();
    expect(screen.queryByText("Reportar dato")).not.toBeInTheDocument();

    fireEvent.keyDown(screen.getByRole("button", { name: "Más acciones" }), { key: "Enter" });
    const opciones = (await screen.findAllByRole("menuitem")).map((opcion) => opcion.textContent);
    expect(opciones).toEqual(["Comparar", "Extraer pliego", "Dossier PDF", "Copiar enlace", "Reportar dato"]);

    // El diálogo se monta fuera del menú: sigue abierto cuando este se cierra.
    fireEvent.click(screen.getByRole("menuitem", { name: "Reportar dato" }));
    expect(await screen.findByRole("dialog", { name: "Reportar un dato incorrecto" })).toBeInTheDocument();
    expect(screen.queryByRole("menuitem")).not.toBeInTheDocument();
  });

  it("lo que está en marcha se ve fuera del menú", () => {
    acciones.dossier.generando = true;
    Object.assign(acciones.pliego, { extrayendo: true, disponible: false });
    pintar();
    expect(screen.getByRole("button", { name: "Extrayendo pliego…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Generando dossier…" })).toBeDisabled();
  });

  it("enseña la baja esperada como estimación", async () => {
    pintar();
    expect(await screen.findByText("12,4%")).toBeInTheDocument();
    expect(screen.getByText("Intervalo 80%: 6,1% – 19,8%")).toBeInTheDocument();
    expect(screen.getAllByText("Estimación").length).toBeGreaterThan(0);
  });

  it("la cuarta cifra son las ofertas esperadas, y sin puntuación no hay cota", async () => {
    pintar();
    expect(await screen.findByText("~4")).toBeInTheDocument();
    cleanup();

    pintar({}, { score: undefined, band: null, score_desglose: undefined });
    expect(screen.queryByText("Puntuación")).not.toBeInTheDocument();
    expect(await screen.findByText("~4")).toBeInTheDocument();
  });

  it("reparte el resto en cinco pestañas y Competencia trae la competencia esperada", async () => {
    pintar();
    const pestanas = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(pestanas).toEqual(["Resumen", "Requisitos", "Competencia", "Pliegos", "Recursos"]);

    fireEvent.click(screen.getByRole("tab", { name: "Competencia" }));
    expect(screen.getByRole("tab", { name: "Competencia" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("heading", { name: "Competencia esperada" })).toBeInTheDocument();
  });

  // Hasta 2026-11 el marco y las modificaciones solo salían en la ficha
  // completa: quien abría el panel desde la tabla no los veía.
  it("en un contrato basado, Competencia empieza por los admitidos de su marco", async () => {
    pintar({}, { sistema_contratacion: "basado_marco" });
    fireEvent.click(screen.getByRole("tab", { name: "Competencia" }));

    const bloque = (await screen.findByRole("heading", { name: "Contrato basado en un acuerdo marco" })).closest(
      "section",
    )!;
    expect(await within(bloque).findByText(/Su marco es el aviso TED 601173-2023/)).toBeInTheDocument();
    const competencia = await screen.findByRole("heading", { name: "Competencia esperada" });
    expect(bloque.compareDocumentPosition(competencia) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("un expediente corriente no pide el marco ni pinta su bloque en Competencia", async () => {
    pintar();
    fireEvent.click(screen.getByRole("tab", { name: "Competencia" }));

    await screen.findByRole("heading", { name: "Competencia esperada" });
    expect(screen.queryByRole("heading", { name: /acuerdo marco|sistema dinámico/i })).not.toBeInTheDocument();
    expect(fetchWithAuth.mock.calls.some(([url]) => String(url).includes("/marco"))).toBe(false);
  });

  it("Resumen enseña las modificaciones publicadas del contrato", () => {
    pintar(
      {},
      {
        modificaciones: {
          items: [
            {
              fuente: "placsp",
              numero: "2",
              fecha_publicacion: "2026-11-10",
              importe_modificacion: 2800,
              importe_modificacion_base: "sin_iva",
              importe_final: 8400,
              importe_final_base: "sin_iva",
            },
          ],
          costes: [
            {
              lote_numero: null,
              adjudicado: 5600,
              final: 8400,
              variacion_pct: 50,
              base: "sin_iva",
            },
          ],
          organo: { n: 1, mediana_pct: null, muestra_minima: 10, base: "sin_iva" },
        },
      },
    );
    const bloque = screen.getByRole("heading", { name: /Modificaciones del contrato/ }).closest("section")!;
    expect(within(bloque).getByText("Tras modificaciones")).toBeInTheDocument();
    expect(within(bloque).getByText("+50,0%")).toBeInTheDocument();
    expect(within(bloque).getByText(/Modificación 2/)).toBeInTheDocument();
  });

  // Lo que manda la API en un expediente sin nada que contar: el objeto viene
  // siempre relleno, con las listas vacías y el órgano a cero.
  it("sin modificaciones ni dato del órgano, Resumen no pinta el bloque", () => {
    pintar(
      {},
      {
        modificaciones: {
          items: [],
          costes: [],
          organo: { n: 0, mediana_pct: null, muestra_minima: 10, base: "sin_iva" },
        },
      },
    );
    expect(screen.queryByRole("heading", { name: /Modificaciones del contrato/ })).not.toBeInTheDocument();
  });

  it("resume bajo las cifras cómo se adjudica y detalla los requisitos en su pestaña", async () => {
    pintar({}, { duracion_valor: 3, duracion_unidad: "ANN", lotes: [] });
    const resumen = (await screen.findByText("Oferta económica")).closest("section")!;
    expect(within(resumen).getByRole("heading", { name: "Cómo se adjudica" })).toBeInTheDocument();
    expect(within(resumen).getByText("80%")).toBeInTheDocument();
    expect(within(resumen).getByText(/Acuerdos de nivel de servicio/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Requisitos" }));
    expect(await screen.findByText("Un solo contrato, sin división en lotes.")).toBeInTheDocument();
    expect(await screen.findByText("Relación de los principales servicios realizados")).toBeInTheDocument();
  });

  it("si los lotes solo están en el anuncio de TED, dice de cuál es el reparto y no niega que los haya", async () => {
    const porDefecto = fetchWithAuth.getMockImplementation()!;
    const criterio = {
      orden: 1,
      padre_orden: null,
      descripcion: "Memoria del lote",
      peso: 100,
      peso_pct: 100,
      es_precio: false,
      tipo_codigo: "quality",
      subtipo_codigo: null,
      nota: null,
    };
    fetchWithAuth.mockImplementation((url: string, ...resto: unknown[]) =>
      url.includes("/condiciones-oficiales")
        ? Promise.resolve({
            licitacion_id: "ted:893925-2026",
            fuente: "ted",
            url_publicacion: null,
            actualizado: "2026-12-25",
            ambitos: ["3", "4"].map((n) => ({
              lote_numero: n,
              lote_titulo: `Título ${n}`,
              criterios: [criterio],
              garantias: [],
              solvencia: [],
            })),
          })
        : porDefecto(url, ...resto),
    );
    pintar({}, { lotes: [] });

    expect(await screen.findByRole("heading", { name: "Cómo se adjudica el lote 3" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Requisitos" }));
    expect(await screen.findByText("Lote 4 · Título 4")).toBeInTheDocument();
    expect(screen.queryByText("Un solo contrato, sin división en lotes.")).not.toBeInTheDocument();
  });

  it("si no se pudo leer la publicación oficial, no afirma que no haya lotes", async () => {
    const porDefecto = fetchWithAuth.getMockImplementation()!;
    fetchWithAuth.mockImplementation((url: string, ...resto: unknown[]) =>
      url.includes("/condiciones-oficiales") ? Promise.reject(new Error("caída")) : porDefecto(url, ...resto),
    );
    pintar({}, { lotes: [] });
    fireEvent.click(screen.getByRole("tab", { name: "Requisitos" }));

    expect(await screen.findByText("No se pudo leer la publicación oficial")).toBeInTheDocument();
    expect(screen.queryByText("Un solo contrato, sin división en lotes.")).not.toBeInTheDocument();
  });

  it("enseña la duración publicada cuando no hay fechas de inicio y fin", () => {
    pintar(
      {},
      {
        fecha_inicio: null,
        fecha_fin: null,
        duracion_valor: 3,
        duracion_unidad: "ANN",
        importe_tipo: "sin_iva",
        importe_con_iva: 1_510_080,
      },
    );
    expect(screen.getByText(/^Sin IVA · 1\.510\.080\s€ con IVA · ejecución de 3 años$/)).toBeInTheDocument();
  });

  it("«Preguntar a la IA» abre el asistente con este expediente", async () => {
    useAsistente.getState().reiniciar();
    pintar();
    fireEvent.click(screen.getByRole("button", { name: "Preguntar a la IA" }));
    await waitFor(() => expect(useAsistente.getState().abierto).toBe(true));
    expect(useAsistente.getState().contexto).toEqual({
      expedientes: [{ id: "PLACSP-1", titulo: "Mantenimiento de la plataforma de tramitación" }],
      origen: "ficha",
    });
  });

  it("abre la ficha completa solo si la pantalla la ofrece", () => {
    const onExpandir = vi.fn();
    pintar({ onExpandir });
    fireEvent.click(screen.getByRole("button", { name: "Abrir la ficha completa" }));
    expect(onExpandir).toHaveBeenCalledOnce();

    cleanup();
    pintar();
    expect(screen.queryByRole("button", { name: "Abrir la ficha completa" })).not.toBeInTheDocument();
  });
});
