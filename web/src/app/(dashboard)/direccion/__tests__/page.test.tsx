/**
 * Dirección: qué pide cada vista y cómo enseña lo que llega. Las cifras llegan
 * hechas: la pantalla pinta valor, diferencia y nota, y por debajo del mínimo
 * el hueco, nunca un número.
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const { apiGet, apiMutate, fetchWithAuth, vista, rol, organizaciones } = vi.hoisted(() => ({
  organizaciones: { actual: [] as { id: number; is_personal: boolean }[] },
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  fetchWithAuth: vi.fn(),
  vista: { actual: "resultado" },
  rol: { actual: "owner" },
}));

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiGet,
  apiMutate,
  fetchWithAuth,
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 21,
  useOrganizations: () => ({ data: organizaciones.actual }),
  useOrganizationMembers: () => ({ data: [] }),
  useRolActivo: () => rol.actual,
}));
vi.mock("@/components/layout/space-shell", () => ({
  useSpaceView: () => ({ view: vista.actual, setView: vi.fn() }),
  SpaceShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

import DireccionPage from "@/app/(dashboard)/direccion/page";
import { ApiError } from "@/lib/api-client";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";

const PONDERADO = {
  clave: "valor_ponderado",
  etiqueta: "Valor ponderado del pipeline",
  valor: 50000,
  unidad: "eur",
  n: 3,
  depende_del_periodo: false,
};

/** Pinta el cuadro con base de sobra, salvo lo que cambie `extra`. */
function pintarCuadro(extra: Record<string, unknown> = {}) {
  apiGet.mockResolvedValue({
    organization_id: 21,
    periodo_desde: "2025-10-09T00:00:00Z",
    anterior_desde: "2024-10-09T00:00:00Z",
    n_minimo: 5,
    cierres: 12,
    cierres_historico: 30,
    perdidas: 0,
    perdidas_n_minimo: 5,
    pendientes_resultado: 0,
    desiertas: 0,
    retiradas: 0,
    radar_quality: null,
    ...extra,
  });
  return renderPage();
}

const renderPage = () => render(<DireccionPage />, { wrapper: conProveedores() });
const llamadasA = (ruta: string) => apiGet.mock.calls.filter(([path]) => path === ruta);
const destino = (nombre: string) => screen.getByRole("link", { name: nombre }).getAttribute("href");

beforeEach(() => {
  irA("/direccion");
});

afterEach(() => {
  for (const doble of [apiGet, apiMutate, fetchWithAuth]) doble.mockReset();
  vista.actual = "resultado";
  rol.actual = "owner";
  organizaciones.actual = [];
});

describe("Dirección › Resultado", () => {
  it("pide 12 meses de la organización activa, y cambiar de periodo reescribe la URL y pide la ventana nueva", async () => {
    pintarCuadro();
    const consultas = () => llamadasA("/api/v1/pursuits/direccion").map(([, opciones]) => opciones.params.query);

    expect(await screen.findByText(/frente al mismo periodo de hace un año/)).toBeInTheDocument();
    expect(consultas()[0].organization_id).toBe(21);
    expect(consultas()[0].period_from).toMatch(/^\d{4}-\d{2}-\d{2}T00:00:00/);
    expect(consultas()[0].period_to).toBeUndefined();

    fireEvent.click(screen.getByRole("button", { name: "Histórico" }));
    await waitFor(() => expect(window.location.search).toBe("?periodo=historico"));
    await waitFor(() => expect(consultas().at(-1).period_from).toBeUndefined());
  });

  it("enseña la cifra con su diferencia y, sin base, la nota en vez de un número", async () => {
    pintarCuadro({
      tarjetas: [
        {
          clave: "tasa_exito",
          etiqueta: "Tasa de éxito",
          valor: 0.4,
          unidad: "pct",
          n: 12,
          n_minimo: 5,
          anterior: 0.3,
          n_anterior: 9,
          delta: 0.1,
          mejor_si: "sube",
        },
        {
          clave: "ciclo_dias",
          etiqueta: "Ciclo de identificada a cerrada (mediana)",
          valor: null,
          unidad: "dias",
          n: 2,
          n_minimo: 5,
          n_anterior: 1,
          anterior: null,
          mejor_si: "baja",
          nota: "Sin base: 2 cierre(s) con fechas; hacen falta 5.",
        },
        PONDERADO,
      ],
      prevision_trimestral: { "2026-Q4": 30000, "2027-Q1": 20000 },
    });

    expect(await screen.findByText("40 %")).toBeInTheDocument();
    expect(screen.getByText("+10 pp frente a 30 % hace un año")).toBeInTheDocument();
    expect(screen.getByText("Sin base")).toBeInTheDocument();
    expect(screen.getByText("Sin base: 2 cierre(s) con fechas; hacen falta 5.")).toBeInTheDocument();
    expect(screen.getByText("Hace un año, sin base: 1 oportunidad.")).toBeInTheDocument();
    expect(screen.getByText(/50\.000\s€/)).toBeInTheDocument();
    expect(screen.getByText("Foto de hoy: no depende del periodo.")).toBeInTheDocument();
    expect(screen.getByText("Sobre 2 oportunidades (mínimo 5)")).toBeInTheDocument();
    expect(screen.getAllByText("Cómo se calcula")).toHaveLength(3);
    // El reparto por trimestre vive en Rendimiento, que lo ve todo el equipo. Sin
    // `periodo`: entra en el histórico, la misma foto de hoy que la tarjeta.
    expect(destino("Reparto por trimestre en Rendimiento")).toBe("/oportunidades?vista=rendimiento");
    expect(screen.getByRole("link", { name: "Embudo completo en Rendimiento" })).toBeVisible();
    expect(screen.queryByText("Previsión por trimestre")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Lo que viene" })).toBeNull();
  });

  it("el titular dice de cuántas abiertas sale lo ponderado, y con abiertas sin importe se va al tablero", async () => {
    const ganado = { clave: "importe_adjudicado", etiqueta: "Importe adjudicado", valor: 310000, unidad: "eur", n: 1 };
    pintarCuadro({ tarjetas: [ganado, { ...PONDERADO, n: 1 }], pipeline_sin_importe: 9 });
    expect(await screen.findByRole("heading", { name: /ganados y .* ponderados/ })).toHaveTextContent(
      /ponderados en 1 oportunidad abierta con importe$/,
    );
    expect(destino("Abrir el tablero de Oportunidades")).toBe("/oportunidades");
    expect(destino("Reparto por trimestre en Rendimiento")).toBe("/oportunidades?vista=rendimiento");
    cleanup();

    pintarCuadro({ tarjetas: [ganado, PONDERADO], pipeline_sin_importe: 0 });
    await screen.findByRole("link", { name: "Reparto por trimestre en Rendimiento" });
    expect(screen.queryByRole("link", { name: "Abrir el tablero de Oportunidades" })).toBeNull();
  });

  it("los cortes llevan su posición frente a la media y pliegan lo que no tiene base", async () => {
    const madrid = { valor: 0.8, n: 10, intervalo_bajo: 0.49, intervalo_alto: 0.94, posicion: "por_encima" };
    pintarCuadro({
      cortes: [
        {
          clave: "organo",
          titulo: "Órgano",
          media: 0.4,
          filas: [{ clave: "Ayuntamiento de Madrid", ...madrid }],
          filas_sin_base: [
            { clave: "Diputación de Soria", n: 2 },
            { clave: "Ayuntamiento de Segovia", n: 1 },
          ],
          cierres_sin_base: 3,
        },
      ],
    });

    expect(await screen.findByText("80 %")).toBeInTheDocument();
    expect(destino("Ayuntamiento de Madrid")).toBe("/mercado?vista=organos&organo_q=Ayuntamiento%20de%20Madrid");
    expect(screen.getByText(/Por encima de la media/)).toBeInTheDocument();
    expect(screen.getByText(/Margen 49–94 %/)).toBeInTheDocument();
    expect(screen.getByText("Y 2 con menos de 5 cierres (3 cierres en total)")).toBeInTheDocument();
  });

  describe("sin ninguna oportunidad", () => {
    const etapa = (nombre: string, usada: number, n = 0) => ({
      etapa: nombre,
      usada,
      observada: null,
      n,
      ganadas: 0,
      n_minimo: 10,
    });
    /** Lo que manda la API para una organización recién creada. */
    const VACIO = {
      cierres: 0,
      cierres_historico: 0,
      pipeline_sin_importe: 0,
      pipeline_plazo_vencido: 0,
      tarjetas: [{ ...PONDERADO, valor: null, n: 0, nota: "Sin base: no hay oportunidades abiertas." }],
      probabilidades_etapa: [etapa("identified", 10), etapa("submitted", 60)],
      objetivo: {
        anio: 2026,
        objetivo_eur: null,
        ganado_eur: 0,
        ganadas_sin_importe: 0,
        previsto_eur: 0,
        falta_eur: null,
        pct: null,
      },
    };

    it("es un solo vacío con el primer paso, y deja lo que ya se puede usar", async () => {
      pintarCuadro({
        ...VACIO,
        historial_publico: { nifs: 0, desde: "2023-10-09", contratos: 0, importe_eur: 0, muestra: [] },
        recomendaciones: ["Revisa los pesos en Mi perfil."],
      });

      expect(await screen.findByText("Todavía no hay resultados que medir")).toBeInTheDocument();
      expect(destino("Ir al Radar")).toBe("/radar");
      expect(screen.queryByText("Sin base")).toBeNull();
      expect(screen.queryByText("Dirección empieza a publicar con 5 cierres")).toBeNull();
      expect(screen.queryByRole("button", { name: "Histórico" })).toBeNull();

      expect(screen.getByRole("link", { name: "Declarar el NIF en Equipo" })).toBeInTheDocument();
      expect(screen.getByText("Revisa los pesos en Mi perfil.")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Fijar el objetivo del año" }));
      expect(await screen.findByLabelText("Importe adjudicado que quieres ganar al año (€)")).toBeInTheDocument();
    });

    it.each([
      ["una abierta sin importe", { pipeline_sin_importe: 1 }],
      ["una abierta con el plazo pasado", { pipeline_plazo_vencido: 1 }],
      [
        "una retirada fuera del periodo",
        { probabilidades_etapa: [etapa("identified", 10, 1), etapa("submitted", 60)] },
      ],
    ])("con %s ya no es ese vacío", async (_caso, extra) => {
      pintarCuadro({ ...VACIO, ...extra });

      expect(await screen.findByText("Dirección empieza a publicar con 5 cierres")).toBeInTheDocument();
      expect(screen.queryByText("Todavía no hay resultados que medir")).toBeNull();
    });
  });

  it("sin base en el histórico da un solo aviso con lo que falta registrar, y la cifra del pipeline", async () => {
    pintarCuadro({
      cierres: 1,
      cierres_historico: 2,
      pendientes_resultado: 1,
      pendientes_resultado_muestra: [
        { pursuit_id: 7, licitacion_id: "ES-7", titulo: "Soporte SAP", desde: "2026-05-01", dias: 160 },
      ],
      tarjetas: [PONDERADO],
      prevision_trimestral: { "2026-Q4": 50000 },
    });

    expect(await screen.findByText("Dirección empieza a publicar con 5 cierres")).toBeInTheDocument();
    expect(destino("Soporte SAP")).toBe("/oportunidades/7");
    expect(screen.getByText("presentada hace 160 días")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reparto por trimestre en Rendimiento" })).toBeInTheDocument();
    for (const ausente of ["Dónde ganamos", "Por qué perdemos", "Previsión por trimestre"]) {
      expect(screen.queryByText(ausente)).toBeNull();
    }
  });

  it("sin base enseña las desiertas y lo que la empresa ya ganó según lo publicado, o cómo llegar a verlo", async () => {
    const historial = {
      nifs: 1,
      desde: "2023-10-09",
      contratos: 7,
      importe_eur: 900000,
      muestra: [{ licitacion_id: "ES/7", organo: "Diputación de Soria", fecha: "2025-02-01", importe_eur: 400000 }],
    };
    const sinBase = { cierres: 0, cierres_historico: 0 };
    pintarCuadro({ ...sinBase, desiertas: 2, historial_publico: historial });
    expect(await screen.findByText(/no sale una tasa de éxito/)).toBeInTheDocument();
    expect(destino("Diputación de Soria")).toBe("/detalle?lic=ES%2F7");
    expect(screen.getByText(/Otras 2 quedaron desiertas/)).toBeInTheDocument();
    cleanup();

    pintarCuadro({ ...sinBase, historial_publico: { ...historial, nifs: 0, contratos: 0, muestra: [] } });
    await screen.findByRole("link", { name: "Declarar el NIF en Equipo" });
    expect(destino("Declarar el NIF en Equipo")).toBe("/equipo?tab=organizacion#nif");
    cleanup();

    // La personal no tiene dónde declararlo: se la manda a crear la de equipo.
    organizaciones.actual = [{ id: 21, is_personal: true }];
    pintarCuadro({ ...sinBase, historial_publico: { ...historial, nifs: 0, contratos: 0, muestra: [] } });
    await screen.findByRole("link", { name: "Crear la organización en Equipo" });
    expect(destino("Crear la organización en Equipo")).toBe("/equipo?tab=organizacion#nueva-organizacion");
    expect(screen.queryByRole("link", { name: "Declarar el NIF en Equipo" })).toBeNull();
  });

  it("el objetivo se fija desde la propia cifra, y solo viaja él: lo demás puede haberlo cambiado otro", async () => {
    fetchWithAuth.mockResolvedValue({ organization_id: 21, tecnologias: ["SAP"] });
    apiMutate.mockResolvedValue({ organization_id: 21 });
    pintarCuadro({
      objetivo: {
        anio: 2026,
        objetivo_eur: null,
        ganado_eur: 300000,
        ganadas_sin_importe: 0,
        previsto_eur: 0,
        falta_eur: null,
        pct: null,
      },
    });

    fireEvent.click(await screen.findByRole("button", { name: "Fijar el objetivo del año" }));
    const campo = await screen.findByLabelText("Importe adjudicado que quieres ganar al año (€)");
    fireEvent.change(campo, { target: { value: "1.500.000" } });
    // Lo que se ha entendido, a la vista antes de guardar.
    expect(screen.getByText(/1\.500\.000\s€ al año/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Guardar objetivo" }));

    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        objetivo_anual_eur: 1500000,
      }),
    );
  });

  it("las probabilidades observadas no se aplican solas, y al usarlas no se tocan las que no tienen base", async () => {
    const base = { ganadas: 6, n_minimo: 10 };
    fetchWithAuth.mockResolvedValue({ organization_id: 21, probabilidades_etapa: { identified: 5 } });
    apiMutate.mockResolvedValue({ organization_id: 21 });
    pintarCuadro({
      probabilidades_etapa: [
        { ...base, etapa: "preparing", usada: 35, observada: 24, n: 25 },
        { ...base, etapa: "submitted", usada: 60, observada: null, n: 8 },
      ],
    });

    expect(await screen.findByText("Sin base (8/10)")).toBeInTheDocument();
    expect(apiMutate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Usar las de tu histórico" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        probabilidades_etapa: { identified: 5, preparing: 24 },
      }),
    );
  });

  it("cuenta aparte lo que no ganó nadie y lo que se dejó a medias", async () => {
    pintarCuadro({
      perdidas: 2,
      desiertas: 3,
      retiradas: 6,
      retiradas_por_motivo: [{ motivo: "sin_capacidad", n: 6, pct: 1 }],
    });

    expect(await screen.findByText(/Otras 3 quedaron desiertas o se anularon/)).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Retiradas por motivo" })).toHaveTextContent("Sin capacidad");
  });

  it("con dos bandas que no se distinguen no dice que falten cierres ni que ordene bien", async () => {
    const banda = { abiertas: 10, resueltas: 10, suficiente: true };
    pintarCuadro({
      radar_ordena_bien: null,
      radar_quality: {
        minimo_por_banda: 5,
        pursuits_con_banda: 20,
        pursuits_total: 20,
        bandas: [
          { ...banda, banda: "Caliente", ganadas: 6, perdidas: 4, precision: 0.6 },
          { ...banda, banda: "Tibia", ganadas: 5, perdidas: 5, precision: 0.5 },
        ],
      },
    });

    expect(await screen.findByText(/puede ser azar/)).toBeInTheDocument();
    expect(screen.queryByText(/hacen falta al menos dos bandas/)).toBeNull();
  });

  it("con base en el histórico pero no en el periodo ofrece el histórico", async () => {
    pintarCuadro({ cierres: 2 });

    fireEvent.click(await screen.findByRole("button", { name: "Ver el histórico (30 cierres)" }));
    await waitFor(() => expect(window.location.search).toBe("?periodo=historico"));
  });

  it("un 403 se explica como rol, no como caída; con el rol ya conocido, ni se pide", async () => {
    const aviso = "Dirección es solo para propietarios y administradores";
    apiGet.mockRejectedValue(new ApiError(403, "Forbidden"));
    renderPage();
    expect(await screen.findByText(aviso)).toBeInTheDocument();
    cleanup();

    apiGet.mockClear();
    rol.actual = "member";
    renderPage();
    expect(await screen.findByText(aviso)).toBeInTheDocument();
    expect(apiGet).not.toHaveBeenCalled();
  });
});

describe("Dirección › otras vistas", () => {
  it("Actividad pide sólo el feed: ni espera al cuadro ni cae con él", async () => {
    vista.actual = "actividad";
    apiGet.mockImplementation((path: string) =>
      path === "/api/v1/pursuits/actividad"
        ? Promise.resolve({ organization_id: 21, items: [], siguiente_cursor: null, filtrado_por_rol: false })
        : Promise.reject(new ApiError(500, "caído")),
    );
    renderPage();

    expect(await screen.findByText("Sin actividad")).toBeInTheDocument();
    expect(llamadasA("/api/v1/pursuits/direccion")).toHaveLength(0);
  });

  it("guarda disponibilidad y simula sin crear tareas ni alterar el plan", async () => {
    vista.actual = "carga";
    const persona = {
      user_id: 1,
      nombre: "Ana",
      horas_semanales: 30,
      ausencias: [],
      semanas: [
        { lunes: "2026-10-05", disponibles: 6, comprometidas: 4, adicionales: 0, sin_cabida: 0 },
        // Nada reservado y aun así 7 h sin sitio: es la semana que más avisa.
        { lunes: "2026-10-12", disponibles: 30, comprometidas: 0, adicionales: 0, sin_cabida: 7 },
      ],
    };
    const tarea = { tarea_id: 4, pursuit_id: 6, titulo: "Redactar memoria", oportunidad: "Soporte SAP", user_id: 1 };
    const plan = { hasta: "2026-12-27", personas: [persona], tareas: [tarea], simulacion: null };
    const carga = {
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 1,
      responsables: [],
      plan,
    };
    apiGet.mockResolvedValue(carga);
    renderPage();
    expect(await screen.findByText("1 oportunidad abierta hoy")).toBeInTheDocument();
    expect(destino("Redactar memoria · Soporte SAP")).toBe("/oportunidades/6#tareas-oferta");
    expect(screen.getByRole("table", { name: "Horas planificadas y disponibles por semana" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: /7 h sin encajar/ })).toHaveClass("bg-warning/15");
    fireEvent.click(await screen.findByText("Editar disponibilidad y ausencias"));
    fireEvent.change(screen.getByLabelText("Día de ausencia"), { target: { value: "2026-10-14" } });
    const datos = { user_id: 1, horas_semanales: 30, ausencias: ["2026-10-14"] };
    apiMutate.mockResolvedValue(datos);
    fireEvent.click(screen.getByRole("button", { name: "Guardar disponibilidad" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/pursuits/direccion/carga?organization_id=21", datos),
    );
    await waitFor(() => expect(apiGet).toHaveBeenCalledTimes(2));
    apiGet.mockResolvedValue({
      ...carga,
      plan: { ...plan, simulacion: { horas: 5, sin_cabida: 3, conflicto: "Faltan horas antes del plazo" } },
    });
    fireEvent.change(screen.getByLabelText("Horas de la nueva oferta"), { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText("Último día de trabajo"), { target: { value: "2026-10-09" } });
    fireEvent.click(screen.getByRole("button", { name: "Simular oferta" }));
    expect(await screen.findByText(/3 h sin encajar/)).toBeInTheDocument();
    expect(apiGet).toHaveBeenLastCalledWith("/api/v1/pursuits/direccion/carga", {
      params: { query: { organization_id: 21, simular_persona: 1, simular_horas: 5, simular_cierre: "2026-10-09" } },
    });
    expect(apiMutate).toHaveBeenCalledTimes(1);
  });

  it("sin horas declaradas lo dice una vez, y la tarea sin nadie no lo repite", async () => {
    vista.actual = "carga";
    const persona = {
      user_id: 1,
      nombre: "Ana",
      horas_semanales: null,
      ausencias: [],
      semanas: [{ lunes: "2026-10-05", disponibles: null, comprometidas: 0, adicionales: 0 }],
    };
    const conflicto = "Sin responsable";
    const tarea = { tarea_id: 4, pursuit_id: 6, titulo: "Redactar memoria", user_id: null, conflicto };
    apiGet.mockResolvedValue({
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 1,
      responsables: [],
      plan: { hasta: "2026-12-27", personas: [persona], tareas: [tarea], simulacion: null },
    });
    renderPage();

    expect(await screen.findByText(/^Nadie ha declarado todavía sus horas/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText(conflicto)).toBeInTheDocument();
    expect(screen.queryByText(/Sin asignación activa/)).toBeNull();
  });

  it("Carga del equipo pide la carga y enseña una fila por persona", async () => {
    vista.actual = "carga";
    const libre = {
      abiertas: 0,
      presentadas: 0,
      importe_en_preparacion_eur: 0,
      sin_importe: 0,
      plazos_proximos: 0,
      plazos_vencidos: 0,
      sin_proxima_accion: 0,
      acciones_vencidas: 0,
    };
    apiGet.mockResolvedValue({
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 3,
      truncado: false,
      responsables: [
        {
          ...libre,
          user_id: 1,
          nombre: "Ana López",
          abiertas: 3,
          presentadas: 1,
          importe_en_preparacion_eur: 250000,
          sin_importe: 1,
          plazos_proximos: 1,
          plazos_vencidos: 4,
          sin_proxima_accion: 2,
        },
        { ...libre, user_id: 2, nombre: "Luis Pérez" },
        {
          ...libre,
          user_id: null,
          nombre: null,
          abiertas: 1,
          sin_importe: 1,
          sin_proxima_accion: 1,
          acciones_vencidas: 1,
        },
      ],
    });
    renderPage();

    expect(await screen.findByText("Luis Pérez")).toBeInTheDocument();
    expect(screen.getByText("3 oportunidades abiertas hoy")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Plazo en 14 días" })).toBeInTheDocument();
    // Cada aviso abre en el tablero las oportunidades que cuenta.
    expect(destino("Ana López")).toBe("/oportunidades?responsable=1");
    expect(destino("1: plazo en 14 días, Ana López")).toBe("/oportunidades?responsable=1&plazo=14d");
    expect(destino("4: plazo vencido, Ana López")).toBe("/oportunidades?responsable=1&plazo=vencido");
    expect(destino("2: sin próxima acción, Ana López")).toBe("/oportunidades?responsable=1&accion=sin_accion");
    expect(destino("1: acción vencida, Sin responsable")).toBe("/oportunidades?responsable=ninguno&accion=vencida");
    // Y dice cuánto importe hay encima de la mesa, no sólo cuántas.
    expect(screen.getByText(/250/)).toBeInTheDocument();
    expect(llamadasA("/api/v1/pursuits/direccion/carga")[0][1]).toEqual({
      params: { query: { organization_id: 21 } },
    });
  });
});
