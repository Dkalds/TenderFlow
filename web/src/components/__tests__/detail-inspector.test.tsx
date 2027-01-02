/**
 * El inspector de /detalle: lo que decide si mirar una licitación va arriba, sin
 * pestañas, y el resto se reparte en cinco.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { conProveedores } from "@/test/proveedores";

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
  useRolActivo: () => "member",
}));
// Las acciones tienen su propio test (`seguir-boton`, `ficha-oportunidad`).
vi.mock("@/components/seguir-boton", () => ({ SeguirBoton: () => <button type="button">Seguir</button> }));
vi.mock("@/components/ficha/ficha-oportunidad", () => ({
  OportunidadBoton: () => <button type="button">Abrir oportunidad</button>,
  DossierBoton: () => null,
  ExtraerPliegoBoton: () => null,
  useDossier: () => acciones.dossier,
  useExtraerPliego: () => acciones.pliego,
}));

import { DetailInspector } from "@/components/detail-inspector";
import { ApiError } from "@/lib/api-client";
import { useAsistente } from "@/lib/asistente-store";

const LICITACION: LicitacionDetail = {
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
  fecha_limite: new Date(Date.now() + 8 * 86_400_000).toISOString(),
  fecha_inicio: "2027-01-01",
  fecha_fin: "2028-12-31",
  descripcion: "Soporte de segundo nivel.",
  score: 78.4,
  band: "Caliente",
  score_desglose: { importe: 82, plazo: 64 },
  risk_flags: ["organo_anula_frecuente"],
};

function criterio(orden: number, descripcion: string, peso: number, extra: object = {}) {
  const base = { padre_orden: null, es_precio: false, tipo_codigo: "OBJ", subtipo_codigo: "2", nota: null };
  return { ...base, orden, descripcion, peso, peso_pct: peso, ...extra };
}

const CONDICIONES = {
  licitacion_id: "PLACSP-1",
  fuente: "placsp",
  url_publicacion: null,
  actualizado: "2026-10-27",
  ambitos: [
    {
      lote_numero: null as string | null,
      lote_titulo: null as string | null,
      criterios: [
        criterio(1, "Oferta económica", 80, { es_precio: true, subtipo_codigo: "1" }),
        criterio(2, "Otros criterios automáticos", 20, { nota: "Acuerdos de nivel de servicio (ANS)" }),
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
      ] as object[],
    },
  ],
};

const RESPUESTAS: [string, unknown][] = [
  ["/prediccion-baja", { p10: 0.061, p50: 0.124, p90: 0.198, serving: "modelo", model_version: 3 }],
  [
    "/escenarios-precio",
    {
      licitacion_id: "PLACSP-1",
      sample_quality: "robusta",
      cohort: ["cpv4", "importe"],
      distribution: {
        n: 39,
        p10_discount: 0,
        p25_discount: 0.04,
        p50_discount: 0.11,
        p75_discount: 0.25,
        p90_discount: 0.31,
      },
    },
  ],
  [
    "/competencia-esperada",
    {
      licitacion_id: "PLACSP-1",
      calculado_en: "2026-10-04",
      ofertas: { ventana_meses: 24, estimacion: 4 },
      incumbente: null,
      rivales: { items: [] },
    },
  ],
  [
    "/marco",
    {
      licitacion_id: "PLACSP-1",
      sistema: "basado_marco",
      identidad_conocida: true,
      marco: null,
      marco_referencia: "TED 601173-2023",
    },
  ],
  ["/ficha-pliego", new ApiError(404, "sin ficha")],
];

/** Lo que no está en `RESPUESTAS` se queda cargando: no es lo que se mira aquí. */
function responder(condiciones: unknown = CONDICIONES, otras: [string, unknown][] = []) {
  fetchWithAuth.mockReset().mockImplementation((url: string) => {
    const respuesta = [...otras, ...RESPUESTAS, ["/condiciones-oficiales", condiciones] as const].find(([ruta]) =>
      url.includes(ruta),
    )?.[1];
    if (respuesta instanceof Error) return Promise.reject(respuesta);
    return respuesta ? Promise.resolve(respuesta) : new Promise(() => {});
  });
}

function pintar(extra?: Partial<LicitacionDetail>, onExpandir?: () => void) {
  render(<DetailInspector licitacion={{ ...LICITACION, ...extra }} onClose={() => {}} onExpandir={onExpandir} />, {
    wrapper: conProveedores(),
  });
}

const abrirPestana = (name: string) => fireEvent.click(screen.getByRole("tab", { name }));
const UN_SOLO_CONTRATO = "Un solo contrato, sin división en lotes.";

beforeEach(() => {
  responder();
  Object.assign(acciones.dossier, { generando: false });
  Object.assign(acciones.pliego, { extrayendo: false, disponible: true });
});

describe("DetailInspector", () => {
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

  it("pone en la cabecera el órgano, el lugar, la fecha límite y a cuánto bajaron los parecidos", async () => {
    pintar();
    const ficha = within(screen.getByRole("complementary", { name: "Ficha de la licitación" }));
    expect(ficha.getByRole("heading", { name: /Mantenimiento de la plataforma/ })).toBeInTheDocument();
    for (const texto of [
      "Dirección General de Sistemas",
      "Sevilla, Andalucía",
      "Fecha límite",
      "8 d para cierre",
      "Ejecución de 24 meses",
      "78,4",
      "Órgano que anula a menudo",
    ]) {
      expect(ficha.getByText(texto)).toBeInTheDocument();
    }
    expect(await ficha.findByText("4% – 25%")).toBeInTheDocument();
    expect(ficha.getByText(/La mitad de 39 adjudicaciones parecidas/)).toBeInTheDocument();
    // La mediana del modelo no mejora a la del segmento: no es una cifra.
    expect(ficha.queryByText("Baja esperada")).not.toBeInTheDocument();

    fireEvent.click(ficha.getByRole("button", { name: "Ver cuáles" }));
    const bloque = screen.getByRole("region", { name: "Bajas en contratos parecidos" });
    await waitFor(() => expect(bloque).toHaveFocus());
  });

  it("si el modelo mejora de verdad, la baja esperada vuelve a la cabecera con su intervalo", async () => {
    responder(CONDICIONES, [["/prediccion-baja", { p10: 0.06, p50: 0.12, p90: 0.2, p50_fiable: true }]]);
    pintar();
    expect(await screen.findByText("Baja esperada")).toBeInTheDocument();
    expect(screen.getByText("12%")).toBeInTheDocument();
    expect(screen.getByText("Lo normal aquí: entre el 6% y el 20%")).toBeInTheDocument();
  });

  it.each([
    [{ baja_real: 0.2, importe_adjudicado: 998_400 }, "Baja real", "20,0%"],
    [{ baja_real: null }, "Baja en lo ya adjudicado", "4% – 25%"],
  ])("lo ya adjudicado enseña su baja real (%o)", async (prediccion, rotulo, cifra) => {
    responder(CONDICIONES, [["/prediccion-baja", prediccion]]);
    pintar();
    expect(await screen.findByText(cifra)).toBeInTheDocument();
    expect(screen.getByText(rotulo)).toBeInTheDocument();
  });

  it("un SDA con la primera fase vencida no dice «vencida» si aún se puede entrar", async () => {
    const vencida = new Date(Date.now() - 20 * 86_400_000).toISOString();
    const otras = fetchWithAuth.getMockImplementation()!;
    fetchWithAuth.mockImplementation((url: string) =>
      url.includes("/marco") ? Promise.resolve({ admite_empresas: true }) : otras(url),
    );
    pintar({ sistema_contratacion: "sda", fecha_limite: vencida });
    expect(await screen.findByText("Sigue admitiendo empresas")).toBeInTheDocument();
    expect(screen.queryByText(/^Vencida/)).not.toBeInTheDocument();
    cleanup();

    pintar({ sistema_contratacion: "marco", fecha_limite: vencida });
    expect(screen.getByText(/^Vencida/)).toBeInTheDocument();
  });

  it("la cuarta cifra son las ofertas esperadas, y sin puntuación no hay cota", async () => {
    pintar();
    expect(await screen.findByText("~4")).toBeInTheDocument();
    cleanup();

    pintar({ score: undefined, band: null, score_desglose: undefined });
    expect(screen.queryByText("Puntuación")).not.toBeInTheDocument();
    expect(await screen.findByText("~4")).toBeInTheDocument();
  });

  it("reparte el resto en cinco pestañas; en un expediente corriente, Competencia no pide el marco", async () => {
    pintar();
    const pestanas = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(pestanas).toEqual(["Resumen", "Requisitos", "Guion", "Competencia", "Documentos"]);

    abrirPestana("Competencia");
    expect(screen.getByRole("tab", { name: "Competencia" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("heading", { name: "Competencia esperada" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /acuerdo marco|sistema dinámico/i })).not.toBeInTheDocument();
    expect(fetchWithAuth.mock.calls.some(([url]) => String(url).includes("/marco"))).toBe(false);
  });

  it("en un contrato basado, Competencia empieza por los admitidos de su marco", async () => {
    pintar({ sistema_contratacion: "basado_marco" });
    abrirPestana("Competencia");

    const titulo = await screen.findByRole("heading", { name: "Contrato basado en un acuerdo marco" });
    const bloque = titulo.closest("section")!;
    expect(await within(bloque).findByText(/Su marco es el aviso TED 601173-2023/)).toBeInTheDocument();
    const competencia = await screen.findByRole("heading", { name: "Competencia esperada" });
    expect(bloque.compareDocumentPosition(competencia) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("Resumen enseña las modificaciones publicadas del contrato", () => {
    pintar({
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
        costes: [{ lote_numero: null, adjudicado: 5600, final: 8400, variacion_pct: 50, base: "sin_iva" }],
        organo: { n: 1, mediana_pct: null, muestra_minima: 10, base: "sin_iva" },
      },
    });
    const bloque = screen.getByRole("heading", { name: /Modificaciones del contrato/ }).closest("section")!;
    for (const texto of ["Tras modificaciones", "+50,0%", /Modificación 2/]) {
      expect(within(bloque).getByText(texto)).toBeInTheDocument();
    }
  });

  it("sin modificaciones ni dato del órgano, Resumen no pinta el bloque", () => {
    // La API manda el objeto siempre relleno: con las listas vacías y el órgano a cero.
    const organo = { n: 0, mediana_pct: null, muestra_minima: 10, base: "sin_iva" as const };
    pintar({ modificaciones: { items: [], costes: [], organo } });
    expect(screen.queryByRole("heading", { name: /Modificaciones del contrato/ })).not.toBeInTheDocument();
  });

  it("Resumen abre con la puntuación y la cronología, antes que lo que publica el anuncio", () => {
    pintar();
    const titulos = within(screen.getByRole("tabpanel", { name: "Resumen" }))
      .getAllByRole("heading")
      .map((titulo) => titulo.textContent);
    expect(titulos.slice(0, 3)).toEqual(["Desglose de la puntuación", "Cronología", "Lo esencial"]);
  });

  it("con qué se gana y todo lo que piden está en Requisitos, y en ninguna otra pestaña", async () => {
    pintar({ duracion_valor: 3, duracion_unidad: "ANN", lotes: [] });
    expect(screen.queryByText("Oferta económica")).not.toBeInTheDocument();

    abrirPestana("Requisitos");
    const criterios = within((await screen.findByText("Oferta económica")).closest("section")!);
    expect(criterios.getByText("80%")).toBeInTheDocument();
    expect(criterios.getByText(/Acuerdos de nivel de servicio/)).toBeInTheDocument();
    expect(screen.getByText(UN_SOLO_CONTRATO)).toBeInTheDocument();
    expect(screen.getByText("Relación de los principales servicios realizados")).toBeInTheDocument();
  });

  it("«Guion de la oferta» lleva a su pestaña sin generar nada", async () => {
    pintar();
    fireEvent.click(screen.getByRole("button", { name: "Guion de la oferta" }));

    const panel = screen.getByRole("tabpanel", { name: "Guion" });
    expect(within(panel).getByRole("heading", { name: "Guion de la oferta técnica" })).toBeInTheDocument();
    await waitFor(() => expect(panel).toHaveFocus());
    expect(fetchWithAuth.mock.calls.some(([url]) => /\/guion/.test(String(url)))).toBe(false);
  });

  it("si los lotes solo están en el anuncio de TED, los enseña y no niega que los haya", async () => {
    const criterios = [criterio(1, "Memoria del lote", 100, { tipo_codigo: "quality", subtipo_codigo: null })];
    responder({
      ...CONDICIONES,
      licitacion_id: "ted:893925-2026",
      fuente: "ted",
      ambitos: ["3", "4"].map((n) => ({
        lote_numero: n,
        lote_titulo: `Título ${n}`,
        criterios,
        garantias: [],
        solvencia: [],
      })),
    });
    pintar({ lotes: [] });

    abrirPestana("Requisitos");
    expect(await screen.findByText("Lote 4 · Título 4")).toBeInTheDocument();
    // Los dos piden lo mismo: se lee una vez, con los dos nombres.
    expect(screen.getByText("Lotes 3 y 4")).toBeInTheDocument();
    expect(screen.getAllByText("Memoria del lote")).toHaveLength(1);
    expect(screen.queryByText(UN_SOLO_CONTRATO)).not.toBeInTheDocument();
  });

  it("si no se pudo leer la publicación oficial, no afirma que no haya lotes", async () => {
    responder(new Error("caída"));
    pintar({ lotes: [] });
    abrirPestana("Requisitos");

    expect(await screen.findByText("No se pudo leer la publicación oficial")).toBeInTheDocument();
    expect(screen.queryByText(UN_SOLO_CONTRATO)).not.toBeInTheDocument();
  });

  it("enseña la duración publicada cuando no hay fechas de inicio y fin", () => {
    pintar({
      fecha_inicio: null,
      fecha_fin: null,
      duracion_valor: 3,
      duracion_unidad: "ANN",
      importe_tipo: "sin_iva",
      importe_con_iva: 1_510_080,
    });
    expect(screen.getByText(/^Sin IVA · 1\.510\.080\s€ con IVA · ejecución de 3 años$/)).toBeInTheDocument();
  });

  it("«Preguntar al asistente» lo abre con este expediente", async () => {
    useAsistente.getState().reiniciar();
    pintar();
    fireEvent.click(screen.getByRole("button", { name: "Preguntar al asistente" }));
    await waitFor(() => expect(useAsistente.getState().abierto).toBe(true));
    expect(useAsistente.getState().contexto).toEqual({
      expedientes: [{ id: "PLACSP-1", titulo: "Mantenimiento de la plataforma de tramitación" }],
      origen: "ficha",
    });
  });

  it("abre la ficha completa solo si la pantalla la ofrece", () => {
    const onExpandir = vi.fn();
    pintar({}, onExpandir);
    fireEvent.click(screen.getByRole("button", { name: "Abrir la ficha completa" }));
    expect(onExpandir).toHaveBeenCalledOnce();

    cleanup();
    pintar();
    expect(screen.queryByRole("button", { name: "Abrir la ficha completa" })).not.toBeInTheDocument();
  });
});
