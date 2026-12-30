/**
 * Dirección: qué pide cada vista y cómo enseña lo que llega.
 *
 * Lo que fija este suite:
 * - El cuadro se pide para la organización activa y con la ventana de la URL
 *   (por defecto, 12 meses). Sin `organization_id` el backend resolvía la
 *   personal y la pantalla salía vacía para un owner.
 * - Cada vista pide sólo lo suyo: Actividad no espera ni depende del cuadro.
 * - Las cifras llegan hechas: la pantalla enseña valor, diferencia y nota,
 *   y por debajo del mínimo el hueco, nunca un número.
 * - Sin base en el histórico hay un único aviso con lo que falta registrar.
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
import { irA, router } from "@/test/navegacion-superficial";

const { apiGet, apiMutate, fetchWithAuth, ApiError, vista, rol } = vi.hoisted(() => ({
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  fetchWithAuth: vi.fn(),
  vista: { actual: "resultado" },
  rol: { actual: "owner" as string | undefined },
  ApiError: class ApiError extends Error {
    constructor(
      public status: number,
      message: string,
    ) {
      super(message);
    }
  },
}));

vi.mock("@/lib/api-client", () => ({ apiGet, apiMutate, fetchWithAuth, ApiError }));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/hooks/use-organization", () => ({
  // Réplica de la real: `undefined` es «todavía no se sabe»; `null`, «no hay
  // ninguna», que sí es una respuesta y deja pasar la consulta.
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 21,
  useOrganizationMembers: () => ({ data: [] }),
  useRolActivo: () => rol.actual,
}));
vi.mock("@/components/layout/space-shell", () => ({
  useSpaceView: () => ({ view: vista.actual, setView: vi.fn() }),
  SpaceShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

import DireccionPage from "@/app/(dashboard)/direccion/page";

function tarjeta(extra: Record<string, unknown>) {
  return { n: 0, n_minimo: 1, universo: "Universo de prueba.", nota: null, ...extra };
}

function cuadro(extra: Record<string, unknown> = {}) {
  return {
    organization_id: 21,
    periodo_desde: "2025-10-09T00:00:00Z",
    anterior_desde: "2024-10-09T00:00:00Z",
    n_minimo: 5,
    cierres: 12,
    cierres_historico: 30,
    tarjetas: [],
    cortes: [],
    perdidas: 0,
    perdidas_n_minimo: 5,
    perdidas_por_motivo: [],
    pendientes_resultado: 0,
    desiertas: 0,
    retiradas: 0,
    radar_quality: null,
    ...extra,
  };
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={qc}>
      <DireccionPage />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  irA("/direccion");
});

afterEach(() => {
  cleanup();
  apiGet.mockReset();
  apiMutate.mockReset();
  fetchWithAuth.mockReset();
  vi.clearAllMocks();
  vista.actual = "resultado";
  rol.actual = "owner";
});

function llamadasA(ruta: string) {
  return apiGet.mock.calls.filter(([path]) => path === ruta);
}

describe("Dirección › Resultado", () => {
  it("pide el cuadro de la organización activa con la ventana de 12 meses", async () => {
    apiGet.mockResolvedValue(cuadro());
    renderPage();

    await waitFor(() => expect(apiGet).toHaveBeenCalled());
    const [, opciones] = llamadasA("/api/v1/pursuits/direccion")[0];
    expect(opciones.params.query.organization_id).toBe(21);
    expect(opciones.params.query.period_from).toMatch(/^\d{4}-\d{2}-\d{2}T00:00:00/);
    expect(opciones.params.query.period_to).toBeUndefined();
    expect(await screen.findByText(/frente al mismo periodo de hace un año/)).toBeTruthy();
  });

  it("cambiar de periodo reescribe la URL sin navegar y pide la ventana nueva", async () => {
    apiGet.mockResolvedValue(cuadro());
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Histórico" }));

    await waitFor(() => expect(window.location.search).toBe("?periodo=historico"));
    await waitFor(() =>
      expect(llamadasA("/api/v1/pursuits/direccion").at(-1)?.[1].params.query.period_from).toBeUndefined(),
    );
    expect(router.push).not.toHaveBeenCalled();
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("enseña la cifra con su diferencia y, sin base, la nota en vez de un número", async () => {
    apiGet.mockResolvedValue(
      cuadro({
        tarjetas: [
          tarjeta({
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
          }),
          tarjeta({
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
          }),
          tarjeta({
            clave: "valor_ponderado",
            etiqueta: "Valor ponderado del pipeline",
            valor: 50000,
            unidad: "eur",
            n: 3,
            depende_del_periodo: false,
          }),
        ],
      }),
    );
    renderPage();

    expect(await screen.findByText("40 %")).toBeTruthy();
    expect(screen.getByText("+10 pp frente a 30 % hace un año")).toBeTruthy();
    expect(screen.getByText("Sin base")).toBeTruthy();
    expect(screen.getByText("Sin base: 2 cierre(s) con fechas; hacen falta 5.")).toBeTruthy();
    expect(screen.getByText("Hace un año, sin base (n = 1).")).toBeTruthy();
    expect(screen.getByText(/50\.000\s€/)).toBeTruthy();
    expect(screen.getByText("Foto de hoy: no depende del periodo.")).toBeTruthy();
    expect(screen.getByText(/n = 2 \(mínimo 5\)/)).toBeTruthy();
    expect(screen.getAllByText("Cómo se calcula")).toHaveLength(3);
  });

  it("la previsión por trimestre no se repite aquí: la cifra lleva a Rendimiento, que la ve todo el equipo", async () => {
    // El reparto por trimestre se pintaba aquí y en Oportunidades ›
    // Rendimiento con el mismo cálculo. Vive allí porque allí lo ve cualquier
    // miembro, y Dirección solo un owner o un admin.
    apiGet.mockResolvedValue(
      cuadro({
        tarjetas: [
          tarjeta({
            clave: "valor_ponderado",
            etiqueta: "Valor ponderado del pipeline",
            valor: 50000,
            unidad: "eur",
            n: 3,
            depende_del_periodo: false,
          }),
        ],
        prevision_trimestral: { "2026-Q4": 30000, "2027-Q1": 20000 },
        probabilidades_etapa_usadas: { identified: 10 },
      }),
    );
    renderPage();

    const enlace = await screen.findByRole("link", { name: "Reparto por trimestre en Rendimiento" });
    // Sin `periodo`: Rendimiento entra en el histórico, que es la misma foto de
    // hoy que la tarjeta.
    expect(enlace.getAttribute("href")).toBe("/oportunidades?vista=rendimiento");
    expect(screen.getByRole("link", { name: "Embudo completo en Rendimiento" })).toBeVisible();
    expect(screen.queryByText("Previsión por trimestre")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Lo que viene" })).toBeNull();
  });

  it("sin base en el histórico, la cifra del pipeline también lleva al reparto", async () => {
    apiGet.mockResolvedValue(
      cuadro({
        cierres: 1,
        cierres_historico: 2,
        tarjetas: [
          tarjeta({
            clave: "valor_ponderado",
            etiqueta: "Valor ponderado del pipeline",
            valor: 50000,
            unidad: "eur",
            n: 3,
            depende_del_periodo: false,
          }),
        ],
        prevision_trimestral: { "2026-Q4": 50000 },
      }),
    );
    renderPage();

    expect(await screen.findByRole("link", { name: "Reparto por trimestre en Rendimiento" })).toBeTruthy();
    expect(screen.queryByText("Previsión por trimestre")).toBeNull();
  });

  it("los cortes llevan su posición frente a la media y pliegan lo que no tiene base", async () => {
    apiGet.mockResolvedValue(
      cuadro({
        cortes: [
          {
            clave: "organo",
            titulo: "Órgano",
            media: 0.4,
            filas: [
              {
                clave: "Ayuntamiento de Madrid",
                valor: 0.8,
                n: 10,
                intervalo_bajo: 0.49,
                intervalo_alto: 0.94,
                posicion: "por_encima",
              },
            ],
            filas_sin_base: [
              { clave: "Diputación de Soria", n: 2 },
              { clave: "Ayuntamiento de Segovia", n: 1 },
            ],
            cierres_sin_base: 3,
          },
        ],
      }),
    );
    renderPage();

    const enlace = await screen.findByRole("link", { name: "Ayuntamiento de Madrid" });
    expect(enlace.getAttribute("href")).toBe("/mercado?vista=organos&organo_q=Ayuntamiento%20de%20Madrid");
    expect(screen.getByText("80 %")).toBeTruthy();
    expect(screen.getByText(/Por encima de la media/)).toBeTruthy();
    expect(screen.getByText(/Margen 49–94 %/)).toBeTruthy();
    expect(screen.getByText("Y 2 con menos de 5 cierres (3 cierres en total)")).toBeTruthy();
  });

  describe("sin ninguna oportunidad", () => {
    /** Lo que manda la API para una organización recién creada. */
    function cuadroVacio(extra: Record<string, unknown> = {}) {
      return cuadro({
        cierres: 0,
        cierres_historico: 0,
        pipeline_sin_importe: 0,
        pipeline_plazo_vencido: 0,
        tarjetas: [
          tarjeta({
            clave: "valor_ponderado",
            etiqueta: "Valor ponderado del pipeline",
            valor: null,
            unidad: "eur",
            depende_del_periodo: false,
            nota: "Sin base: no hay oportunidades abiertas.",
          }),
        ],
        probabilidades_etapa: [
          { etapa: "identified", usada: 10, observada: null, n: 0, ganadas: 0, n_minimo: 10 },
          { etapa: "submitted", usada: 60, observada: null, n: 0, ganadas: 0, n_minimo: 10 },
        ],
        objetivo: {
          anio: 2026,
          objetivo_eur: null,
          ganado_eur: 0,
          ganadas_sin_importe: 0,
          previsto_eur: 0,
          falta_eur: null,
          pct: null,
        },
        ...extra,
      });
    }

    it("es un solo vacío con el primer paso, y deja lo que ya se puede usar", async () => {
      apiGet.mockResolvedValue(
        cuadroVacio({
          historial_publico: { nifs: 0, desde: "2023-10-09", contratos: 0, importe_eur: 0, muestra: [] },
          recomendaciones: ["Revisa los pesos en Mi perfil."],
        }),
      );
      renderPage();

      expect(await screen.findByText("Todavía no hay resultados que medir")).toBeTruthy();
      expect(screen.getByRole("link", { name: "Ir al Radar" }).getAttribute("href")).toBe("/radar");
      expect(screen.queryByText("Sin base")).toBeNull();
      expect(screen.queryByText("Dirección empieza a publicar con 5 cierres")).toBeNull();
      expect(screen.queryByRole("button", { name: "Histórico" })).toBeNull();

      expect(screen.getByRole("link", { name: "Declarar el NIF en Equipo" })).toBeTruthy();
      expect(screen.getByText("Revisa los pesos en Mi perfil.")).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Fijar el objetivo del año" }));
      expect(await screen.findByLabelText("Importe adjudicado que quieres ganar al año (€)")).toBeTruthy();
    });

    it.each([
      ["una abierta sin importe", { pipeline_sin_importe: 1 }],
      ["una abierta con el plazo pasado", { pipeline_plazo_vencido: 1 }],
      [
        "una retirada fuera del periodo",
        {
          probabilidades_etapa: [
            { etapa: "identified", usada: 10, observada: null, n: 1, ganadas: 0, n_minimo: 10 },
            { etapa: "submitted", usada: 60, observada: null, n: 0, ganadas: 0, n_minimo: 10 },
          ],
        },
      ],
    ])("con %s ya no es ese vacío", async (_caso, extra) => {
      apiGet.mockResolvedValue(cuadroVacio(extra));
      renderPage();

      expect(await screen.findByText("Dirección empieza a publicar con 5 cierres")).toBeTruthy();
      expect(screen.queryByText("Todavía no hay resultados que medir")).toBeNull();
    });
  });

  it("sin base en el histórico da un solo aviso con lo que falta registrar", async () => {
    apiGet.mockResolvedValue(
      cuadro({
        cierres: 1,
        cierres_historico: 2,
        pendientes_resultado: 1,
        pendientes_resultado_muestra: [
          { pursuit_id: 7, licitacion_id: "ES-7", titulo: "Soporte SAP", desde: "2026-05-01", dias: 160 },
        ],
      }),
    );
    renderPage();

    expect(await screen.findByText("Dirección empieza a publicar con 5 cierres")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Soporte SAP" }).getAttribute("href")).toBe("/oportunidades/7");
    expect(screen.getByText("presentada hace 160 días")).toBeTruthy();
    expect(screen.queryByText("Dónde ganamos")).toBeNull();
    expect(screen.queryByText("Por qué perdemos")).toBeNull();
  });

  it("sin base, las desiertas y las retiradas del periodo no desaparecen", async () => {
    apiGet.mockResolvedValue(cuadro({ cierres: 0, cierres_historico: 0, desiertas: 2, retiradas: 0 }));
    renderPage();
    expect(await screen.findByText(/Otras 2 quedaron desiertas/)).toBeTruthy();
  });

  it("sin base enseña lo que la empresa ya ganó según lo publicado, o cómo llegar a verlo", async () => {
    const historial = {
      nifs: 1,
      desde: "2023-10-09",
      contratos: 7,
      importe_eur: 900000,
      muestra: [{ licitacion_id: "ES/7", organo: "Diputación de Soria", fecha: "2025-02-01", importe_eur: 400000 }],
    };
    apiGet.mockResolvedValue(cuadro({ cierres: 0, cierres_historico: 0, historial_publico: historial }));
    renderPage();
    const contrato = await screen.findByRole("link", { name: "Diputación de Soria" });
    expect(contrato.getAttribute("href")).toBe("/detalle?lic=ES%2F7");
    expect(screen.getByText(/no sale una tasa de éxito/)).toBeTruthy();
    cleanup();

    apiGet.mockResolvedValue(
      cuadro({
        cierres: 0,
        cierres_historico: 0,
        historial_publico: { ...historial, nifs: 0, contratos: 0, muestra: [] },
      }),
    );
    renderPage();
    const declarar = await screen.findByRole("link", { name: "Declarar el NIF en Equipo" });
    expect(declarar.getAttribute("href")).toBe("/equipo?tab=organizacion#nif");
  });

  it("el objetivo se fija desde la propia cifra, conservando el resto de los ajustes", async () => {
    apiGet.mockResolvedValue(
      cuadro({
        objetivo: {
          anio: 2026,
          objetivo_eur: null,
          ganado_eur: 300000,
          ganadas_sin_importe: 0,
          previsto_eur: 0,
          falta_eur: null,
          pct: null,
        },
      }),
    );
    fetchWithAuth.mockResolvedValue({
      organization_id: 21,
      tecnologias: ["SAP"],
      probabilidades_etapa: { submitted: 40 },
    });
    apiMutate.mockResolvedValue({ organization_id: 21 });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Fijar el objetivo del año" }));
    const campo = await screen.findByLabelText("Importe adjudicado que quieres ganar al año (€)");
    fireEvent.change(campo, { target: { value: "1.500.000" } });
    // Lo que se ha entendido, a la vista antes de guardar.
    expect(screen.getByText(/1\.500\.000\s€ al año/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Guardar objetivo" }));

    await waitFor(() =>
      // Solo el objetivo: lo demás puede haberlo cambiado otro administrador.
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        objetivo_anual_eur: 1500000,
      }),
    );
  });

  it("las probabilidades observadas no se aplican solas, y al usarlas no se tocan las que no tienen base", async () => {
    const etapa = (clave: string, usada: number, observada: number | null, n: number) => ({
      etapa: clave,
      usada,
      observada,
      n,
      ganadas: 6,
      n_minimo: 10,
    });
    apiGet.mockResolvedValue(
      cuadro({ probabilidades_etapa: [etapa("preparing", 35, 24, 25), etapa("submitted", 60, null, 8)] }),
    );
    fetchWithAuth.mockResolvedValue({ organization_id: 21, probabilidades_etapa: { identified: 5 } });
    apiMutate.mockResolvedValue({ organization_id: 21 });
    renderPage();

    expect(await screen.findByText("Sin base (8/10)")).toBeTruthy();
    expect(apiMutate).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Usar las de tu histórico" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        probabilidades_etapa: { identified: 5, preparing: 24 },
      }),
    );
  });

  it("cuenta aparte lo que no ganó nadie y lo que se dejó a medias", async () => {
    apiGet.mockResolvedValue(
      cuadro({
        perdidas: 2,
        desiertas: 3,
        retiradas: 6,
        retiradas_por_motivo: [{ motivo: "sin_capacidad", n: 6, pct: 1 }],
      }),
    );
    renderPage();

    expect(await screen.findByText(/Otras 3 quedaron desiertas o se anularon/)).toBeTruthy();
    expect(screen.getByRole("list", { name: "Retiradas por motivo" }).textContent).toContain("Sin capacidad");
  });

  it("con dos bandas que no se distinguen no dice que falten cierres ni que ordene bien", async () => {
    const banda = (nombre: string, ganadas: number) => ({
      banda: nombre,
      abiertas: 10,
      resueltas: 10,
      ganadas,
      perdidas: 10 - ganadas,
      precision: ganadas / 10,
      suficiente: true,
    });
    apiGet.mockResolvedValue(
      cuadro({
        radar_ordena_bien: null,
        radar_quality: {
          minimo_por_banda: 5,
          pursuits_con_banda: 20,
          pursuits_total: 20,
          bandas: [banda("Caliente", 6), banda("Tibia", 5)],
        },
      }),
    );
    renderPage();

    expect(await screen.findByText(/puede ser azar/)).toBeTruthy();
    expect(screen.queryByText(/hacen falta al menos dos bandas/)).toBeNull();
  });

  it("con base en el histórico pero no en el periodo ofrece el histórico", async () => {
    apiGet.mockResolvedValue(cuadro({ cierres: 2, cierres_historico: 30 }));
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Ver el histórico (30 cierres)" }));
    await waitFor(() => expect(window.location.search).toBe("?periodo=historico"));
  });

  it("un 403 se explica como rol, no como caída", async () => {
    apiGet.mockRejectedValue(new ApiError(403, "Forbidden"));
    renderPage();

    expect(await screen.findByText("Dirección es solo para propietarios y administradores")).toBeTruthy();
  });

  it("con el rol ya conocido, un member ve el aviso sin pedir nada", async () => {
    rol.actual = "member";
    renderPage();

    expect(await screen.findByText("Dirección es solo para propietarios y administradores")).toBeTruthy();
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

    expect(await screen.findByText("Sin actividad")).toBeTruthy();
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
    expect(await screen.findByText("1 oportunidad abierta hoy")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Redactar memoria · Soporte SAP" }).getAttribute("href")).toBe(
      "/oportunidades/6#tareas-oferta",
    );
    expect(screen.getByRole("table", { name: "Horas planificadas y disponibles por semana" })).toBeTruthy();
    expect(screen.getByRole("cell", { name: /7 h sin encajar/ }).className).toContain("bg-warning/15");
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
    expect(await screen.findByText(/3 h sin encajar/)).toBeTruthy();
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
    const tarea = {
      tarea_id: 4,
      pursuit_id: 6,
      titulo: "Redactar memoria",
      user_id: null,
      conflicto: "Sin responsable",
    };
    apiGet.mockResolvedValue({
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 1,
      responsables: [],
      plan: { hasta: "2026-12-27", personas: [persona], tareas: [tarea], simulacion: null },
    });
    renderPage();

    expect(await screen.findByText(/^Nadie ha declarado todavía sus horas/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.getByText("Sin responsable")).toBeTruthy();
    expect(screen.queryByText(/Sin asignación activa/)).toBeNull();
  });

  it("Carga del equipo pide la carga y enseña una fila por persona", async () => {
    vista.actual = "carga";
    apiGet.mockResolvedValue({
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 3,
      truncado: false,
      responsables: [
        {
          user_id: 1,
          nombre: "Ana López",
          abiertas: 3,
          presentadas: 1,
          importe_en_preparacion_eur: 250000,
          sin_importe: 1,
          plazos_proximos: 1,
          plazos_vencidos: 4,
          sin_proxima_accion: 2,
          acciones_vencidas: 0,
        },
        {
          user_id: 2,
          nombre: "Luis Pérez",
          abiertas: 0,
          presentadas: 0,
          importe_en_preparacion_eur: 0,
          sin_importe: 0,
          plazos_proximos: 0,
          plazos_vencidos: 0,
          sin_proxima_accion: 0,
          acciones_vencidas: 0,
        },
        {
          user_id: null,
          nombre: null,
          abiertas: 1,
          presentadas: 0,
          importe_en_preparacion_eur: 0,
          sin_importe: 1,
          plazos_proximos: 0,
          plazos_vencidos: 0,
          sin_proxima_accion: 1,
          acciones_vencidas: 1,
        },
      ],
    });
    renderPage();

    expect(await screen.findByText("Ana López")).toBeTruthy();
    expect(screen.getByText("3 oportunidades abiertas hoy")).toBeTruthy();
    expect(screen.getByText("Luis Pérez")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Plazo en 14 días" })).toBeTruthy();
    // Cada aviso abre en el tablero las oportunidades que cuenta.
    const enlace = (nombre: string) => screen.getByRole("link", { name: nombre }).getAttribute("href");
    expect(enlace("Ana López")).toBe("/oportunidades?responsable=1");
    expect(enlace("1: plazo en 14 días, Ana López")).toBe("/oportunidades?responsable=1&plazo=14d");
    expect(enlace("4: plazo vencido, Ana López")).toBe("/oportunidades?responsable=1&plazo=vencido");
    expect(enlace("2: sin próxima acción, Ana López")).toBe("/oportunidades?responsable=1&accion=sin_accion");
    expect(enlace("1: acción vencida, Sin responsable")).toBe("/oportunidades?responsable=ninguno&accion=vencida");
    // Y dice cuánto importe hay encima de la mesa, no sólo cuántas.
    expect(screen.getByText(/250/)).toBeTruthy();
    expect(llamadasA("/api/v1/pursuits/direccion/carga")[0][1]).toEqual({
      params: { query: { organization_id: 21 } },
    });
  });
});
