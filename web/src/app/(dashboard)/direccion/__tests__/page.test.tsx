/**
 * Dirección: qué pide cada vista y cómo enseña lo que llega. Las cifras llegan
 * hechas: la pantalla las coloca y las dice, y por debajo del mínimo cuenta
 * cuántos cierres faltan, nunca un número.
 */
import * as React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

const { apiGet, apiMutate, fetchWithAuth, exito, vista, rol, organizaciones } = vi.hoisted(() => ({
  organizaciones: { actual: [] as { id: number; is_personal: boolean }[] },
  apiGet: vi.fn(),
  apiMutate: vi.fn(),
  fetchWithAuth: vi.fn(),
  exito: vi.fn(),
  vista: { actual: "resultado" },
  rol: { actual: "owner" },
}));

vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  apiGet,
  apiMutate,
  fetchWithAuth,
}));
vi.mock("@/lib/toast", () => ({ toast: { success: exito, error: vi.fn() } }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 21,
  useOrganizations: () => ({ data: organizaciones.actual }),
  useOrganizationMembers: () => ({ data: [] }),
  useRolActivo: () => rol.actual,
  usePuedeEscribir: () => true,
}));
vi.mock("@/components/layout/space-shell", () => ({
  useSpaceView: () => ({ view: vista.actual, setView: vi.fn() }),
  SpaceShell: ({ actions, children }: { actions?: React.ReactNode; children: React.ReactNode }) => (
    <div>
      {actions}
      {children}
    </div>
  ),
}));

import DireccionPage from "@/app/(dashboard)/direccion/page";
import { ApiError } from "@/lib/api-client";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";

const OBJETIVO = {
  anio: 2026,
  objetivo_eur: null,
  ganado_eur: 300000,
  ganadas_sin_importe: 0,
  previsto_eur: 0,
  falta_eur: null,
  pct: null,
};
const CUMBRE = {
  hoy: "2026-10-15",
  ganadas: [{ pursuit_id: 1, titulo: "Soporte SAP", cliente: "Renfe", importe_eur: 300000, fecha: "2026-03-01" }],
  presentadas: [{ pursuit_id: 2, titulo: "Mantenimiento", cliente: "Aena", importe_eur: 150000 }],
  presentadas_despues: 0,
  presentadas_sin_importe: 0,
  fin_previsto_eur: 380000,
  fin_historico_eur: null,
  delta_eur: 50000,
};
/** Cuadro con base de sobra, salvo lo que cambie `extra`. */
const CUADRO = {
  organization_id: 21,
  periodo_desde: "2025-10-09T00:00:00Z",
  anterior_desde: "2024-10-09T00:00:00Z",
  n_minimo: 5,
  cierres: 12,
  ganadas: 5,
  cierres_historico: 30,
  perdidas: 0,
  perdidas_n_minimo: 5,
  perdidas_sin_motivo: 0,
  pendientes_resultado: 0,
  pipeline_sin_importe: 0,
  desiertas: 0,
  retiradas: 0,
  radar_quality: null,
};

/** Contesta el cuadro a su ruta y, a lo demás (las señales del Radar), una lista vacía. */
function pintarCuadro(extra: Record<string, unknown> = {}) {
  apiGet.mockImplementation((ruta: string) =>
    Promise.resolve(ruta === "/api/v1/pursuits/direccion" ? { ...CUADRO, ...extra } : { opportunities: [], items: [] }),
  );
  return renderPage();
}

const renderPage = () => render(<DireccionPage />, { wrapper: conProveedores() });
const llamadasA = (ruta: string) => apiGet.mock.calls.filter(([path]) => path === ruta);
const destino = (nombre: string | RegExp) => screen.getByRole("link", { name: nombre }).getAttribute("href");
const boton = (name: string | RegExp) => screen.getByRole("button", { name });

beforeEach(() => {
  irA("/direccion");
});

afterEach(() => {
  for (const doble of [apiGet, apiMutate, fetchWithAuth, exito]) doble.mockReset();
  vista.actual = "resultado";
  rol.actual = "owner";
  organizaciones.actual = [];
});

describe("Dirección › Resultado", () => {
  it("pide 12 meses de la organización activa, y cambiar de periodo reescribe la URL y pide la ventana nueva", async () => {
    pintarCuadro();
    const consultas = () => llamadasA("/api/v1/pursuits/direccion").map(([, opciones]) => opciones.params.query);

    const historico = await screen.findByRole("button", { name: "Histórico" });
    expect(consultas()[0].organization_id).toBe(21);
    expect(consultas()[0].period_from).toMatch(/^\d{4}-\d{2}-\d{2}T00:00:00/);
    expect(consultas()[0].period_to).toBeUndefined();

    fireEvent.click(historico);
    await waitFor(() => expect(window.location.search).toBe("?periodo=historico"));
    await waitFor(() => expect(consultas().at(-1).period_from).toBeUndefined());
  });

  it("la cabecera dice lo ganado, cómo va y en qué acabaría, y marcar una oferta responde «¿y si la ganas?»", async () => {
    pintarCuadro({ cumbre: CUMBRE, objetivo: { ...OBJETIVO, objetivo_eur: 400000 } });

    expect(await screen.findByRole("heading", { name: /^300\.000\s€ ganados de 400\.000\s€/ })).toHaveTextContent(
      /Vas 50\.000\s€ por delante de 2025, pero lo previsto te deja en 380\.000\s€\.$/,
    );
    const oferta = boton(/^Aena 150\.000\s€: ¿y si la ganas\?$/);
    expect(screen.getByText("Una oferta decide el año. ¿La ganas?")).toBeInTheDocument();
    fireEvent.click(oferta);
    expect(oferta).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/^Con esa, 450\.000\s€\. ¡Llegas!$/)).toBeInTheDocument();
  });

  it("las presentadas sin importe se dicen: no se dibujan, pero esperan resultado", async () => {
    pintarCuadro({ cumbre: { ...CUMBRE, presentadas_sin_importe: 2 }, objetivo: OBJETIVO });
    expect(await screen.findByRole("link", { name: "A 2 más les falta el importe" })).toHaveAttribute(
      "href",
      "/oportunidades?importe=presentadas_sin_importe",
    );
    cleanup();
    pintarCuadro({ cumbre: { ...CUMBRE, presentadas: [], presentadas_sin_importe: 1 }, objetivo: OBJETIVO });
    expect(await screen.findByText("Una oferta espera resultado y no tiene importe.")).toBeInTheDocument();
    expect(destino("Ponle el importe")).toBe("/oportunidades?importe=presentadas_sin_importe");
  });

  it("dice cuánto hay que presentar para llegar, salvo sin cierres con los que saberlo", async () => {
    const extra = {
      cumbre: { ...CUMBRE, fin_historico_eur: 400000, por_presentar_eur: 2000000 },
      objetivo: { ...OBJETIVO, objetivo_eur: 1000000 },
    };
    pintarCuadro(extra);
    expect(
      await screen.findByText(/^Si ganas como siempre, te quedas en 400\.000\s€: para llegar tienes que presentar/),
    ).toHaveTextContent(/presentar otros 2\sM\s€ que se decidan en 2026\.$/);
    // Ni ganando la que queda se llega: no decide el año.
    expect(screen.getByText("Una oferta espera resultado. ¿La ganas?")).toBeInTheDocument();
    cleanup();

    pintarCuadro({ ...extra, cierres: 2, cierres_historico: 2 });
    await screen.findByRole("heading", { name: /cierres para saber cuánto ganas/ });
    expect(screen.queryByText(/Si ganas como siempre/)).toBeNull();
  });

  it("el año pasado se ve entero, con su objetivo y sin nada por decidir, y se vuelve a este", async () => {
    const pasado = {
      objetivo: { ...OBJETIVO, anio: 2025, objetivo_eur: 800000, ganado_eur: 900000, falta_eur: 0 },
      cumbre: {
        ...CUMBRE,
        hoy: "2025-12-31",
        ganadas: [{ pursuit_id: 9, titulo: "Nóminas", cliente: "Adif", importe_eur: 900000, fecha: "2025-11-20" }],
        presentadas: [],
        delta_eur: 200000,
      },
    };
    pintarCuadro({ cumbre: CUMBRE, objetivo: OBJETIVO, anio_anterior: pasado });

    fireEvent.click(await screen.findByRole("button", { name: /^Ver 2025 \(900\.000\s€\)$/ }));
    await waitFor(() => expect(window.location.search).toBe("?periodo=anio_pasado"));
    expect(screen.getByRole("heading", { name: /^900\.000\s€ ganados de 800\.000\s€ en 2025/ })).toHaveTextContent(
      /: objetivo cumplido\. Ganaste 200\.000\s€ más que en 2024\.$/,
    );
    expect(screen.getByRole("list", { name: "Contratos ganados en 2025, del primero al último" })).toHaveTextContent(
      "Adif",
    );
    expect(screen.queryByRole("region", { name: "Ofertas sin resultado" })).toBeNull();
    // Su objetivo se corrige como el de 2025: el de este año no cambia.
    apiMutate.mockResolvedValue({ organization_id: 21 });
    fireEvent.click(boton("Corregir el objetivo"));
    fireEvent.change(await screen.findByLabelText("Lo que querías ganar en 2025 (€)"), { target: { value: "950000" } });
    expect(screen.getByText(/^950\.000\s€ en 2025\. El de este año no cambia\.$/)).toBeInTheDocument();
    fireEvent.click(boton("Guardar objetivo"));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        objetivo_anual_eur: 950000,
        objetivo_anio: 2025,
      }),
    );
    // La ventana es la misma para lo de abajo, y acaba con el año.
    await waitFor(() => {
      const { period_from: desde, period_to: hasta } = llamadasA("/api/v1/pursuits/direccion").at(-1)![1].params.query;
      expect([desde, hasta].map((dia) => dia.slice(4))).toEqual(Array(2).fill("-01-01T00:00:00.000Z"));
      expect(Number(hasta.slice(0, 4)) - Number(desde.slice(0, 4))).toBe(1);
    });

    fireEvent.click(boton("Ver 2026"));
    await waitFor(() => expect(window.location.search).toBe(""));
    expect(screen.getByRole("region", { name: "Ofertas sin resultado" })).toBeInTheDocument();
  });

  it("dice qué contratos se acaban y cuántos no tienen renovación; sin ninguno, o en un año cerrado, nada", async () => {
    const contratos = (vencen: number, sin: number, cuadro: Record<string, unknown> = {}) => {
      const resumen = {
        vencen_6_meses: vencen,
        vencen_6_meses_importe_eur: 450000,
        sin_renovacion_preparada: sin,
      };
      apiGet.mockImplementation((ruta: string) => {
        if (ruta === "/api/v1/pursuits/cartera/resumen") return Promise.resolve(resumen);
        return Promise.resolve(
          ruta === "/api/v1/pursuits/direccion" ? { ...CUADRO, ...cuadro } : { opportunities: [], items: [] },
        );
      });
      renderPage();
    };
    contratos(3, 2);
    expect(
      await screen.findByRole("heading", { name: /^Se te acaban 3 contratos antes de seis meses, por 450\.000\s€$/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("2 no tienen la renovación preparada.")).toBeInTheDocument();
    expect(destino("Ver los contratos")).toBe("/oportunidades?vista=cartera");
    cleanup();

    contratos(1, 1);
    expect(await screen.findByRole("heading", { name: /^Se te acaba un contrato antes/ })).toBeInTheDocument();
    expect(screen.getByText("No tiene la renovación preparada.")).toBeInTheDocument();
    cleanup();

    // Es de hoy: al mirar un año que ya acabó no pinta nada.
    const pasado = { objetivo: { ...OBJETIVO, anio: 2025 }, cumbre: { ...CUMBRE, hoy: "2025-12-31" } };
    contratos(3, 2, { cumbre: CUMBRE, objetivo: OBJETIVO, anio_anterior: pasado });
    await screen.findByText(/Se te acaban 3 contratos/);
    fireEvent.click(boton(/^Ver 2025/));
    await waitFor(() => expect(screen.queryByText(/Se te acaba/)).toBeNull());
    cleanup();
    irA("/direccion");

    contratos(0, 0);
    await screen.findByRole("navigation", { name: "Más preguntas, en Detalle" });
    await waitFor(() => expect(llamadasA("/api/v1/pursuits/cartera/resumen")).not.toHaveLength(0));
    expect(screen.queryByText(/Se te acaba/)).toBeNull();
  });

  it("un contrato demasiado fino para pulsarlo se dice igual, sin ser un enlace", async () => {
    const fino = {
      pursuit_id: 7,
      titulo: "Licencias",
      cliente: "Aemet",
      tecnologia: "SAP",
      importe_eur: 2000,
      fecha: "2026-04-01",
    };
    pintarCuadro({ cumbre: { ...CUMBRE, ganadas: [...CUMBRE.ganadas, fino] }, objetivo: OBJETIVO });
    expect(await screen.findByRole("link", { name: /^Renfe 300\.000/ })).toHaveAttribute("href", "/oportunidades/1");
    // Nombre e importe, lo que se ve, van primero (WCAG 2.5.3).
    expect(screen.getByText(/^Aemet 2\.?000\s€, SAP, ganada el 1 abr$/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Aemet/ })).toBeNull();
  });

  it("la hoja responde cuánto, dónde y por qué no, y cada fila abre su capa de Detalle", async () => {
    irA("/direccion?periodo=anio");
    const sap = { clave: "SAP", valor: 0.8, n: 5, ganadas: 4, intervalo_bajo: 0.6, posicion: "por_encima" };
    pintarCuadro({
      ganadas_anterior: 3,
      cierres_anterior: 9,
      perdidas: 7,
      tarjetas: [{ clave: "tasa_exito", etiqueta: "Tasa de éxito", valor: 5 / 12, unidad: "pct", n: 12 }],
      cortes: [{ clave: "tecnologia", titulo: "Tecnología", media: 0.4, filas: [sap] }],
      perdidas_por_motivo: [
        { motivo: "precio", n: 5, pct: 5 / 7 },
        { motivo: "sin_codificar", n: 2, pct: 2 / 7 },
      ],
    });

    expect(await screen.findByRole("heading", { name: "Ganas 4 de cada 10" })).toBeInTheDocument();
    expect(screen.getByText("5 de 12 cerradas este año. Hace un año, 3 de 9.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Tu fuerte es SAP." })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Más de la mitad se te va por precio" })).toBeInTheDocument();
    expect(destino(/^SAP/)).toBe("/direccion?vista=detalle&capa=donde&periodo=anio");
    expect(destino(/^Precio/)).toBe("/direccion?vista=detalle&capa=perdidas&periodo=anio");
    expect(destino("¿Te fías del previsto?")).toBe("/direccion?vista=detalle&capa=previsto&periodo=anio");
  });

  it("las que esperan resultado se abren desde la cabecera y se cierran con el diálogo del tablero", async () => {
    fetchWithAuth.mockResolvedValue({
      id: 7,
      version: 3,
      status: "submitted",
      outcome: "pending",
      titulo: "Soporte SAP",
    });
    pintarCuadro({
      cumbre: CUMBRE,
      objetivo: OBJETIVO,
      pendientes_resultado: 1,
      pendientes_resultado_muestra: [
        { pursuit_id: 7, licitacion_id: "ES-7", titulo: "Soporte SAP", desde: "2026-05-01", dias: 160 },
      ],
    });

    fireEvent.click(await screen.findByRole("button", { name: /oferta sin resultado desde mayo: apúntalo/ }));
    expect(await screen.findByRole("heading", { name: "¿Qué pasó con esta oferta?" })).toHaveFocus();
    fireEvent.click(boton("La perdí"));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(fetchWithAuth.mock.calls[0][0]).toBe("/api/v1/pursuits/7?organization_id=21");
    // Abrir el diálogo no cierra nada: falta el motivo.
    expect(apiMutate).not.toHaveBeenCalled();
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
      ganadas: 0,
      cierres_historico: 0,
      pipeline_plazo_vencido: 0,
      tarjetas: [{ clave: "valor_ponderado", etiqueta: "Valor ponderado", unidad: "eur", valor: null, n: 0 }],
      probabilidades_etapa: [etapa("identified", 10), etapa("submitted", 60)],
      objetivo: { ...OBJETIVO, ganado_eur: 0 },
    };
    const SIN_NIF = { nifs: 0, desde: "2023-10-09", contratos: 0, importe_eur: 0, muestra: [] };

    it("empieza por el objetivo y la primera oportunidad, y deja lo que ya se puede usar", async () => {
      pintarCuadro({
        ...VACIO,
        historial_publico: SIN_NIF,
        recomendaciones: ["Revisa los pesos en Mi perfil."],
      });

      expect(await screen.findByRole("heading", { name: "¿Hasta dónde quieres llegar?" })).toBeInTheDocument();
      expect(screen.getByRole("heading", { name: "Con cinco cierres sabrás cuánto ganas" })).toBeInTheDocument();
      expect(await screen.findByRole("heading", { name: "Abre tu primera oportunidad" })).toBeInTheDocument();
      expect(destino("Ir al Radar")).toBe("/radar");
      expect(boton("Importar histórico")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Histórico" })).toBeNull();

      expect(screen.getByRole("link", { name: "Declarar el NIF" })).toBeInTheDocument();
      expect(screen.getByText(/Revisa los pesos en/)).toBeInTheDocument();
      fireEvent.click(boton("Fijar el objetivo del año"));
      expect(await screen.findByLabelText("Importe adjudicado que quieres ganar al año (€)")).toBeInTheDocument();
    });

    it("con el NIF declarado propone objetivos sobre lo ganado el año pasado, y elegir uno lo guarda", async () => {
      apiMutate.mockResolvedValue({ organization_id: 21, objetivo_anual_eur: 1250000 });
      pintarCuadro({
        ...VACIO,
        historial_publico: {
          ...SIN_NIF,
          nifs: 1,
          contratos: 4,
          importe_eur: 1000000,
          anio_anterior: {
            anio: 2025,
            contratos: 4,
            importe_eur: 1000000,
            muestra: [{ licitacion_id: "ES/7", organo: "Renfe", fecha: "2025-02-01", importe_eur: 400000 }],
            objetivos: [{ clave: "un_cuarto_mas", importe_eur: 1250000 }],
          },
        },
      });

      expect(await screen.findByText(/^En 2025 ganaste 1 M\s?€ en 4 contratos/)).toBeInTheDocument();
      fireEvent.click(boton(/^Un 25 % más/));
      await waitFor(() =>
        expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
          objetivo_anual_eur: 1250000,
        }),
      );
    });

    it("Detalle no abre seis capas vacías: manda a empezar por el objetivo", async () => {
      vista.actual = "detalle";
      pintarCuadro(VACIO);
      expect(await screen.findByText("Todavía no hay resultados que mirar")).toBeInTheDocument();
      expect(destino("Empezar por el objetivo")).toBe("/direccion");
      expect(screen.queryByRole("button", { name: "Histórico" })).toBeNull();
    });

    it.each([
      ["una abierta sin importe", { pipeline_sin_importe: 1 }],
      ["una abierta con el plazo pasado", { pipeline_plazo_vencido: 1 }],
      [
        "una retirada fuera del periodo",
        { probabilidades_etapa: [etapa("identified", 10, 1), etapa("submitted", 60)] },
      ],
    ])("con %s ya no es el primer día", async (_caso, extra) => {
      pintarCuadro({ ...VACIO, ...extra });

      expect(await screen.findByRole("heading", { name: "Con cinco cierres sabrás cuánto ganas" })).toBeInTheDocument();
      expect(screen.queryByText("¿Hasta dónde quieres llegar?")).toBeNull();
      expect(screen.queryByText("Abre tu primera oportunidad")).toBeNull();
    });
  });

  it("sin base en el histórico cuenta los cierres que faltan y pide los resultados que los darían", async () => {
    pintarCuadro({
      cierres: 2,
      cierres_historico: 2,
      probabilidades_etapa: [{ etapa: "identified", usada: 10, observada: null, n: 2, ganadas: 1, n_minimo: 10 }],
      pendientes_resultado: 1,
      pendientes_resultado_muestra: [
        { pursuit_id: 7, licitacion_id: "ES-7", titulo: "Soporte SAP", desde: "2026-05-01", dias: 160 },
      ],
      cumbre: { ...CUMBRE, presentadas: [] },
      objetivo: OBJETIVO,
    });

    expect(
      await screen.findByRole("heading", { name: "Te faltan tres cierres para saber cuánto ganas" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/^Llevas 1 ganada y 1 perdida\./)).toBeInTheDocument();
    expect(boton("Importar histórico")).toBeInTheDocument();
    expect(destino("Soporte SAP")).toBe("/oportunidades/7");
    expect(screen.getByText("presentada hace 160 días")).toBeInTheDocument();
    // Ni tasas, ni en qué acabaría el año, ni un periodo que cambiar.
    expect(screen.queryByText(/de cada 10/)).toBeNull();
    expect(screen.queryByText(/lo previsto/i)).toBeNull();
    expect(screen.queryByRole("button", { name: "Histórico" })).toBeNull();
  });

  it("sin base enseña lo que la empresa ya ganó según lo publicado, o cómo llegar a verlo", async () => {
    const historial = { nifs: 1, desde: "2023-10-09", contratos: 7, importe_eur: 900000, muestra: [] };
    const sinBase = { cierres: 0, cierres_historico: 0 };
    pintarCuadro({ ...sinBase, historial_publico: historial });
    // Y que de ahí no sale cuánto gana: las derrotas no se publican.
    expect(await screen.findByText(/^Desde 2023 has ganado 7 contratos por 900\.000\s€/)).toHaveTextContent(
      /no cuentan para saber cuánto ganas\.$/,
    );
    cleanup();

    pintarCuadro({ ...sinBase, historial_publico: { ...historial, nifs: 0, contratos: 0 } });
    await screen.findByRole("link", { name: "Declarar el NIF" });
    expect(destino("Declarar el NIF")).toBe("/equipo?tab=organizacion#nif");
    cleanup();

    // La personal no tiene dónde declararlo: se la manda a crear la de equipo.
    organizaciones.actual = [{ id: 21, is_personal: true }];
    pintarCuadro({ ...sinBase, historial_publico: { ...historial, nifs: 0, contratos: 0 } });
    await screen.findByRole("link", { name: "Crear la organización" });
    expect(destino("Crear la organización")).toBe("/equipo?tab=organizacion#nueva-organizacion");
    expect(screen.queryByRole("link", { name: "Declarar el NIF" })).toBeNull();
  });

  it("el objetivo se fija desde la propia cifra, y solo viaja él: lo demás puede haberlo cambiado otro", async () => {
    fetchWithAuth.mockResolvedValue({ organization_id: 21, tecnologias: ["SAP"] });
    apiMutate.mockResolvedValue({ organization_id: 21 });
    pintarCuadro({ cumbre: CUMBRE, objetivo: OBJETIVO });

    fireEvent.click(await screen.findByRole("button", { name: "Fijar el objetivo del año" }));
    const campo = await screen.findByLabelText("Importe adjudicado que quieres ganar al año (€)");
    fireEvent.change(campo, { target: { value: "1.500.000" } });
    // Lo que se ha entendido, a la vista antes de guardar.
    expect(screen.getByText(/1\.500\.000\s€ al año/)).toBeInTheDocument();
    fireEvent.click(boton("Guardar objetivo"));

    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        objetivo_anual_eur: 1500000,
        objetivo_anio: 2026,
      }),
    );
  });

  it("con base en el histórico pero no en el periodo ofrece el histórico", async () => {
    pintarCuadro({ cierres: 2 });

    expect(await screen.findByText("Solo hay 2 cierres en los últimos 12 meses")).toBeInTheDocument();
    fireEvent.click(boton("Ver el histórico (30 cierres)"));
    await waitFor(() => expect(window.location.search).toBe("?periodo=historico"));
  });

  it("un 403 se explica como rol, no como caída; con el rol ya conocido, ni se pide", async () => {
    const aviso = "Dirección es solo para propietarios y administradores";
    apiGet.mockRejectedValue(new ApiError(403, "Forbidden"));
    renderPage();
    expect(await screen.findByText(aviso)).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
    cleanup();

    apiGet.mockClear();
    rol.actual = "member";
    renderPage();
    expect(await screen.findByText(aviso)).toBeInTheDocument();
    expect(apiGet).not.toHaveBeenCalled();
    // Tres pestañas con el mismo aviso no llevan a nada; a quién pedírselo, sí.
    expect(screen.queryByRole("tab")).toBeNull();
    // A un propietario: quien administra no puede nombrar administradores.
    expect(screen.getByText(/pide a un propietario que te haga administrador\.$/)).toBeInTheDocument();
    expect(destino("Ver quién es propietario")).toBe("/equipo");
  });
});

describe("Dirección › Detalle", () => {
  /** Abre Detalle por la capa pedida. */
  const pintarCapa = (capa: string, extra: Record<string, unknown>) => {
    vista.actual = "detalle";
    irA(`/direccion?vista=detalle&capa=${capa}`);
    return pintarCuadro(extra);
  };

  it("las seis preguntas van con su respuesta, hay una abierta y la elegida queda en la URL", async () => {
    vista.actual = "detalle";
    irA("/direccion?vista=detalle");
    pintarCuadro({ perdidas: 2 });

    const previsto = await screen.findByRole("button", { name: /¿Te fías del previsto\?/ });
    expect(previsto).toHaveAttribute("aria-expanded", "true");
    expect(boton("Histórico")).toBeInTheDocument();
    const cierres = boton(/¿Qué pasó con cada una\?/);
    expect(cierres).toHaveTextContent("12 cierres: 5 ganados y 2 perdidos.");
    expect(cierres).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(cierres);
    await waitFor(() => expect(cierres).toHaveAttribute("aria-expanded", "true"));
    expect(window.location.search).toBe("?vista=detalle&capa=cierres");
    expect(previsto).toHaveAttribute("aria-expanded", "false");
  });

  it("las probabilidades observadas no se aplican solas, y al usarlas no se tocan las que no tienen base", async () => {
    const base = { ganadas: 6, n_minimo: 10 };
    fetchWithAuth.mockResolvedValue({ organization_id: 21, probabilidades_etapa: { identified: 5 } });
    apiMutate.mockResolvedValue({ organization_id: 21 });
    pintarCapa("previsto", {
      probabilidades_etapa: [
        { ...base, etapa: "preparing", usada: 35, observada: 24, n: 25 },
        { ...base, etapa: "submitted", usada: 60, observada: null, n: 8 },
      ],
    });

    expect(await screen.findByText("Faltan 2 cierres")).toBeInTheDocument();
    expect(apiMutate).not.toHaveBeenCalled();
    fireEvent.click(boton("Usar tu histórico"));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/organizations/21/settings", {
        probabilidades_etapa: { identified: 5, preparing: 24 },
      }),
    );
    // Cambia el previsto de todo el equipo: se puede volver atrás.
    expect(await screen.findByRole("button", { name: "Deshacer" })).toBeInTheDocument();
  });

  it("enseña lo que se preveía cada mes, frente a cómo acabó el año y a lo que se cuenta hoy", async () => {
    const mes = (fecha: string, fin_previsto_eur: number) => ({ mes: fecha, fin_previsto_eur });
    const suyo = { ...OBJETIVO, anio: 2025, ganado_eur: 900000, ganadas_sin_importe: 2 };
    const anio_anterior = { objetivo: suyo, cumbre: CUMBRE };
    const extra = { cumbre: CUMBRE, objetivo: OBJETIVO, probabilidades_etapa: [] };
    pintarCapa("previsto", {
      ...extra,
      anio_anterior,
      previstos: [mes("2025-03-01", 1200000), mes("2025-12-01", 950000), mes("2026-09-01", 500000)],
    });
    expect(
      await screen.findByRole("heading", { name: /^En marzo de 2025 decías 1,2\sM\s?€ y acabaste en 900\.000\s€$/ }),
    ).toBeInTheDocument();
    // Lo que falta en esa cifra, dicho: si no, el previsto parecería fallar más.
    expect(screen.getByText("2 ganadas no tienen importe y no suman.")).toBeInTheDocument();
    const pasado = screen.getByRole("list", { name: "Previsto de cada mes de 2025" });
    expect(within(pasado).getAllByRole("listitem")).toHaveLength(2);
    expect(
      screen.getByRole("heading", { name: /^En septiembre decías 500\.000\s€ y hoy cuentas 380\.000\s€$/ }),
    ).toBeInTheDocument();
    cleanup();

    // Con solo el de este mes no hay con qué comparar: se dice desde cuándo lo habrá.
    pintarCapa("previsto", { ...extra, previstos: [mes("2026-10-01", 380000)] });
    expect(await screen.findByText(/^A partir de noviembre verás aquí/)).toBeInTheDocument();
    cleanup();

    // Sin cierres apuntados no se sabe en cuánto acabó, y sin fotos no se promete nada.
    pintarCapa("previsto", { ...extra, previstos: [mes("2025-03-01", 1200000), mes("2026-10-01", 380000)] });
    expect(await screen.findByText(/^A partir de noviembre verás aquí/)).toBeInTheDocument();
    expect(screen.queryByText(/acabaste en/)).toBeNull();
    cleanup();
    pintarCapa("previsto", extra);
    await screen.findByText("Cómo acabaría 2026");
    expect(screen.queryByText(/verás aquí/)).toBeNull();
  });

  it("los cortes llevan su posición frente a la media, su margen y aparte lo que no tiene base", async () => {
    const madrid = {
      valor: 0.8,
      n: 10,
      ganadas: 8,
      intervalo_bajo: 0.49,
      intervalo_alto: 0.94,
      posicion: "por_encima",
    };
    pintarCapa("donde", {
      cortes: [
        {
          clave: "organo",
          titulo: "Órgano",
          media: 0.4,
          filas: [{ clave: "Ayuntamiento de Madrid", ...madrid }],
          filas_sin_base: [
            { clave: "Diputación de Soria", n: 2, ganadas: 1 },
            { clave: "Ayuntamiento de Segovia", n: 1, ganadas: 0 },
          ],
          cierres_sin_base: 3,
        },
      ],
    });

    const fila = (await screen.findByRole("list", { name: "Cuánto ganas por cliente" })).firstElementChild!;
    expect(destino("Ayuntamiento de Madrid")).toBe("/organos/ficha?organo=Ayuntamiento%20de%20Madrid");
    expect(fila).toHaveTextContent("8 de 10");
    expect(fila).toHaveTextContent("Por encima de tu media: margen 49–94 %");
    expect(screen.getByText("Tu media, 40 %")).toBeInTheDocument();
    expect(
      screen.getByText(/^Con menos de 5 cierres: Diputación de Soria, 1 de 2; Ayuntamiento de Segovia, 0 de 1\.$/),
    ).toBeInTheDocument();
  });

  it("cuenta aparte lo que no ganó nadie y lo que se dejó a medias", async () => {
    pintarCapa("perdidas", {
      perdidas: 2,
      desiertas: 3,
      retiradas: 6,
      retiradas_por_motivo: [{ motivo: "sin_capacidad", n: 6, pct: 1 }],
    });

    const monton = async (nombre: string) =>
      (await screen.findByRole("heading", { name: nombre })).closest("section") as HTMLElement;
    expect(await monton("Te la ganaron, 2")).toHaveTextContent("Con 5 pérdidas verás el reparto por motivo.");
    expect(await monton("Te retiraste, 6")).toHaveTextContent("Sin capacidad");
    expect(await monton("Desiertas")).toHaveTextContent("3Nadie ganó");
    expect(boton(/¿Por qué no salen\?/)).toHaveTextContent("Te retiraste de 6. En 6 faltaba equipo.");
    expect(destino("Ver el equipo")).toBe("/direccion?vista=carga");
  });

  it("un motivo de pérdida abre los cierres que lo sostienen, ya filtrados y con el foco en ellos", async () => {
    const cierre = { ganada: false, cerrada: "2026-10-08", oferta_eur: 1000, preventa_eur: null };
    pintarCapa("perdidas", {
      perdidas: 5,
      perdidas_por_motivo: [
        { motivo: "precio", n: 4, pct: 0.8 },
        { motivo: "tecnica", n: 1, pct: 0.2 },
      ],
      retrospectiva: [
        { ...cierre, pursuit_id: 1, titulo: "Uno", motivo: "precio" },
        { ...cierre, pursuit_id: 2, titulo: "Dos", motivo: "tecnica" },
        { ...cierre, pursuit_id: 3, titulo: "Tres", motivo: null, ganada: true },
      ],
    });

    fireEvent.click(await screen.findByRole("button", { name: "Precio, 4. Ver cuáles" }));
    const cierres = boton(/¿Qué pasó con cada una\?/);
    await waitFor(() => expect(cierres).toHaveFocus());
    expect(cierres).toHaveTextContent("4 perdidos por precio.");
    expect(screen.getByRole("link", { name: "Uno" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Dos" })).toBeNull();
    fireEvent.click(boton(/^Ganados/));
    expect(screen.getByRole("link", { name: "Tres" })).toHaveAttribute("href", "/oportunidades/3");
  });

  it("dice cuántos cierres pide cada porcentaje, con los mínimos que manda la API", async () => {
    pintarCapa("cierres", {
      probabilidades_etapa: [{ etapa: "submitted", usada: 60, observada: null, n: 0, ganadas: 0, n_minimo: 10 }],
      radar_quality: { minimo_por_banda: 8, pursuits_con_banda: 0, pursuits_total: 0, bandas: [] },
    });
    expect(await screen.findByText(/^Con menos de 5 cierres no hay porcentaje/)).toHaveTextContent(
      "En cada etapa del previsto hacen falta 10, porque esa cifra se puede llevar a tus ajustes. En cada banda del Radar hacen falta 8.",
    );
  });

  it("con dos bandas que no se distinguen no dice que falten cierres ni que ordene bien", async () => {
    const banda = { abiertas: 10, resueltas: 10, suficiente: true };
    pintarCapa("radar", {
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

    // Con su respuesta entera: ni «faltan cierres» ni un «sí».
    expect(await screen.findByRole("button", { name: /¿Acierta el Radar\?/ })).toHaveTextContent(
      "¿Acierta el Radar?Aún no se sabe: la diferencia puede ser azar.",
    );
    expect(screen.queryByText(/más se sabrá/)).toBeNull();
    expect(destino("Ver el embudo en Oportunidades")).toBe("/oportunidades?vista=rendimiento");
  });
});

describe("Dirección › Equipo", () => {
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
    expect(await screen.findByText("1 oportunidad abierta hoy, persona a persona")).toBeInTheDocument();
    expect(destino("Redactar memoria · Soporte SAP")).toBe("/oportunidades/6#tareas-oferta");
    expect(screen.getByRole("table", { name: "Horas planificadas y disponibles por semana" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: /7 h sin encajar/ })).toHaveClass("bg-warning/15");
    fireEvent.click(await screen.findByText("Editar disponibilidad y ausencias"));
    fireEvent.change(screen.getByLabelText("Día de ausencia"), { target: { value: "2026-10-14" } });
    const datos = { user_id: 1, horas_semanales: 30, ausencias: ["2026-10-14"] };
    apiMutate.mockResolvedValue(datos);
    fireEvent.click(boton("Guardar disponibilidad"));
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
    fireEvent.click(boton("Simular oferta"));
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

  it("las tareas van por lo que les pasa: el conflicto se dice una vez, y las planificadas al final", async () => {
    vista.actual = "carga";
    const sinHoras = "Sin disponibilidad declarada o miembro inactivo";
    const tarea = (tarea_id: number, titulo: string, extra: object = {}) => ({
      ...{ tarea_id, pursuit_id: 6, titulo, user_id: 1 },
      ...extra,
    });
    apiGet.mockResolvedValue({
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 1,
      responsables: [],
      plan: {
        hasta: "2026-12-27",
        personas: [{ user_id: 1, nombre: "Ana", horas_semanales: 30, ausencias: [], semanas: [] }],
        tareas: [
          tarea(1, "Memoria", { inicio: "2026-10-12", fin: "2026-10-14" }),
          tarea(2, "Precio", { conflicto: sinHoras }),
          tarea(3, "Anexos", { conflicto: "Faltan horas antes del plazo", sin_cabida: 7 }),
          tarea(4, "Solvencia", { conflicto: sinHoras }),
        ],
        simulacion: null,
      },
    });
    renderPage();

    const rotulos = (await screen.findAllByRole("heading", { level: 3 })).map((h) => h.textContent);
    expect(rotulos.slice(-3)).toEqual([`${sinHoras} (2)`, "Faltan horas antes del plazo (1)", "Planificadas (1)"]);
    const grupo = screen.getByRole("heading", { name: `${sinHoras} (2)` }).parentElement!;
    expect(within(grupo).getAllByRole("link")).toHaveLength(2);
    expect(screen.getByText("7 h sin encajar")).toBeInTheDocument();
  });

  it("los avisos llevan una fila por persona, y cada uno abre en el tablero lo que cuenta", async () => {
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
    expect(screen.getByText("3 oportunidades abiertas hoy, persona a persona")).toBeInTheDocument();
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

  describe("el reparto", () => {
    const oferta = (
      pursuit_id: number,
      cliente: string,
      horas: number,
      dias: number,
      tareas: number[],
      caben_en: number[],
      responsable_user_id: number | null = null,
    ) => ({
      pursuit_id,
      responsable_user_id,
      version: 4,
      cliente,
      titulo: `Servicio para ${cliente}`,
      horas,
      dias,
      cierre: "2026-10-20",
      tareas,
      caben_en,
      faltarian: 0,
    });
    const persona = (
      user_id: number,
      nombre: string,
      disponibles: number | null,
      ofertas: ReturnType<typeof oferta>[],
    ) => {
      const comprometidas = ofertas.reduce((total, { horas }) => total + horas, 0);
      const libres = disponibles == null ? null : disponibles - comprometidas;
      return { user_id, nombre, disponibles, comprometidas, libres, ofertas };
    };
    const conReparto = (personas: ReturnType<typeof persona>[], sin_asignar: ReturnType<typeof oferta>[] = []) => ({
      organization_id: 21,
      hoy: "2026-10-09",
      horizonte_dias: 14,
      total_abiertas: 3,
      responsables: [],
      plan: {
        hasta: "2026-12-27",
        personas: personas.map(({ user_id, nombre }) => ({
          user_id,
          nombre,
          horas_semanales: 35,
          ausencias: [],
          semanas: [],
        })),
        tareas: [],
        simulacion: null,
      },
      proxima: { semanas: 4, hasta: "2026-11-08", personas, sin_asignar, sin_horas: 2, sin_fecha: 0 },
    });
    const renfe = oferta(5, "Renfe", 48, 12, [51, 52], [3], 1);
    const adif = oferta(6, "Adif", 100, 5, [61], []);
    const ana = persona(1, "Ana", 100, [adif, renfe]);
    const marta = persona(2, "Marta", 60, [oferta(8, "Aena", 40, 20, [81], [3])]);
    const irene = persona(3, "Irene", 100, []);

    beforeEach(() => {
      vista.actual = "carga";
    });

    it("dice a quién le sobra, propone lo que cabe en otra persona y pasa la oferta con sus tareas, con vuelta atrás", async () => {
      apiGet.mockResolvedValue(conReparto([ana, marta, irene]));
      apiMutate.mockResolvedValue({ version: 5 });
      renderPage();

      expect(
        await screen.findByRole("heading", { name: "A Ana le sobran 48 horas de trabajo. Irene está libre." }),
      ).toBeInTheDocument();
      // La que le quita el exceso, no la de Adif: elegida de entrada.
      expect(boton("Renfe, 48 horas, cierra en 12 días. La lleva Ana")).toHaveAttribute("aria-pressed", "true");
      expect(boton("Marta, no le cabe. Pasar igualmente")).toBeEnabled();

      const tras = conReparto([persona(1, "Ana", 100, [adif]), marta, persona(3, "Irene", 100, [renfe])]);
      apiGet.mockResolvedValue(tras);
      fireEvent.click(within(screen.getByRole("group", { name: "Pasar esta oferta a" })).getByText("Irene"));
      await waitFor(() => expect(exito).toHaveBeenCalledWith("Renfe: ahora la lleva Irene", expect.anything()));
      expect(apiMutate.mock.calls.map(([metodo, ruta]) => `${metodo} ${ruta.split("?")[0]}`)).toEqual([
        "PATCH /api/v1/pursuits/5/tasks/51",
        "PATCH /api/v1/pursuits/5/tasks/52",
        "PATCH /api/v1/pursuits/5",
      ]);
      expect(apiMutate.mock.calls[0][2]).toMatchObject({ responsable_user_id: 3 });
      expect(apiMutate.mock.calls[2][2]).toEqual({ responsible_user_id: 3, expected_version: 4 });
      expect(await screen.findByRole("button", { name: /^Renfe.*La lleva Irene$/ })).toHaveAttribute(
        "aria-pressed",
        "true",
      );

      apiMutate.mockClear();
      exito.mock.calls[0][1].action.onClick();
      await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(3));
      // Con la versión que dejó el cambio: si alguien la ha movido después, no se pisa.
      expect(apiMutate.mock.calls[2][2]).toEqual({ responsible_user_id: 1, expected_version: 5 });
      expect(apiMutate.mock.calls[0][2]).toMatchObject({ responsable_user_id: 1 });
    });

    it("varias pequeñas pasan juntas, y deshacer sigue con las demás aunque una ya no se pueda", async () => {
      const pequenas = [oferta(11, "Soria", 2, 9, [111], [3], 1), oferta(12, "Teruel", 2, 9, [121], [3], 2)];
      apiGet.mockResolvedValue(conReparto([persona(1, "Ana", 100, [adif, ...pequenas]), marta, irene]));
      apiMutate.mockResolvedValue({ version: 5 });
      renderPage();

      // El plazo es el de la primera, no el de las dos.
      fireEvent.click(await screen.findByRole("button", { name: /^Otras 2, 4 horas, la primera cierra en 9 días/ }));
      // Una la lleva Ana y la otra Marta: no se dice que las lleve Ana.
      expect(screen.getByText("Sus tareas son de Ana. La primera cierra en 9 días.")).toBeInTheDocument();
      fireEvent.click(within(screen.getByRole("group", { name: "Pasar esta oferta a" })).getByText("Irene"));
      await waitFor(() => expect(exito).toHaveBeenCalledWith("2 ofertas pequeñas: pasan a Irene", expect.anything()));
      const rutas = ["/api/v1/pursuits/11/tasks/111", "/api/v1/pursuits/12/tasks/121", "/api/v1/pursuits/11"];
      expect(apiMutate.mock.calls.map(([, ruta]) => ruta.split("?")[0])).toEqual(rutas);

      apiMutate.mockClear();
      apiMutate.mockRejectedValueOnce(new ApiError(404, "Not Found"));
      exito.mock.calls[0][1].action.onClick();
      await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(3));
      expect(apiMutate.mock.calls.map(([, ruta]) => ruta.split("?")[0])).toEqual(rutas);
    });

    it("si la oferta la lleva otra persona, lo dice y solo pasan las tareas", async () => {
      const ajena = { ...renfe, responsable_user_id: 2 };
      apiGet.mockResolvedValue(conReparto([persona(1, "Ana", 100, [adif, ajena]), marta, irene]));
      apiMutate.mockResolvedValue({});
      renderPage();

      expect(await screen.findByText(/^La lleva Marta; estas tareas son de Ana\./)).toBeInTheDocument();
      fireEvent.click(within(screen.getByRole("group", { name: "Pasar esta oferta a" })).getByText("Irene"));
      await waitFor(() => expect(exito).toHaveBeenCalledWith("Renfe: sus tareas pasan a Irene", expect.anything()));
      expect(apiMutate.mock.calls.map(([, ruta]) => ruta.split("?")[0])).toEqual([
        "/api/v1/pursuits/5/tasks/51",
        "/api/v1/pursuits/5/tasks/52",
      ]);
    });

    it("si algo no pasa, para ahí, no lo da por hecho y vuelve a pedir el reparto", async () => {
      apiGet.mockResolvedValue(conReparto([ana, irene]));
      apiMutate.mockRejectedValue(new ApiError(404, "Not Found"));
      renderPage();

      fireEvent.click(within(await screen.findByRole("group", { name: "Pasar esta oferta a" })).getByText("Irene"));
      const pedidos = apiGet.mock.calls.length;
      await waitFor(() => expect(apiMutate).toHaveBeenCalled());
      await waitFor(() => expect(apiGet.mock.calls.length).toBeGreaterThan(pedidos));
      await waitFor(() =>
        expect(
          within(screen.getByRole("group", { name: "Pasar esta oferta a" }))
            .getByText("Irene")
            .closest("button"),
        ).toBeEnabled(),
      );
      expect(apiMutate).toHaveBeenCalledTimes(1);
      expect(exito).not.toHaveBeenCalled();
    });

    it("si falla a medias, deja la oferta como estaba, y el segundo intento va con la versión nueva", async () => {
      apiGet.mockResolvedValueOnce(conReparto([ana, irene]));
      // Pasan las tareas; el responsable no, porque alguien ha tocado la oferta entretanto.
      const movida = { ...renfe, version: 7 };
      apiGet.mockResolvedValue(conReparto([persona(1, "Ana", 100, [adif, movida]), irene]));
      apiMutate.mockResolvedValueOnce({}).mockResolvedValueOnce({});
      apiMutate.mockRejectedValueOnce(new ApiError(409, "Conflict")).mockResolvedValue({ version: 8 });
      renderPage();

      const aIrene = () => within(screen.getByRole("group", { name: "Pasar esta oferta a" })).getByText("Irene");
      await screen.findByRole("group", { name: "Pasar esta oferta a" });
      fireEvent.click(aIrene());
      await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(5));
      expect(apiMutate.mock.calls.slice(3).map(([, ruta, cuerpo]) => [ruta.split("?")[0], cuerpo])).toEqual([
        ["/api/v1/pursuits/5/tasks/51", expect.objectContaining({ responsable_user_id: 1 })],
        ["/api/v1/pursuits/5/tasks/52", expect.objectContaining({ responsable_user_id: 1 })],
      ]);
      expect(exito).not.toHaveBeenCalled();

      await waitFor(() => expect(aIrene().closest("button")).toBeEnabled());
      fireEvent.click(aIrene());
      await waitFor(() => expect(exito).toHaveBeenCalled());
      expect(apiMutate.mock.calls[7][2]).toEqual({ responsible_user_id: 3, expected_version: 7 });
    });

    it("lo que no lleva nadie va primero, y deshacer lo deja sin nadie otra vez", async () => {
      apiGet.mockResolvedValue(conReparto([irene], [{ ...renfe, responsable_user_id: null }]));
      apiMutate.mockResolvedValue({});
      renderPage();

      expect(
        await screen.findByRole("heading", {
          name: "Nadie va pasado. Una oferta no la lleva nadie. Irene está libre.",
        }),
      ).toBeInTheDocument();
      const [primera] = screen.getAllByRole("heading", { level: 3 });
      expect(primera).toHaveTextContent("Sin asignar");
      fireEvent.click(within(screen.getByRole("group", { name: "Pasar esta oferta a" })).getByText("Irene"));
      await waitFor(() => expect(exito).toHaveBeenCalled());
      apiMutate.mockClear();
      exito.mock.calls[0][1].action.onClick();
      await waitFor(() => expect(apiMutate).toHaveBeenCalledTimes(3));
      expect(apiMutate.mock.calls[0][2]).toMatchObject({ limpiar_responsable: true });
      expect(apiMutate.mock.calls[2][2]).toMatchObject({ responsible_user_id: null });
    });

    it.each([
      [null, true],
      [100, false],
    ])("con trabajo y estas horas puestas: %s, los avisos salen abiertos: %s", async (disponibles, abiertos) => {
      apiGet.mockResolvedValue(conReparto([persona(1, "Ana", disponibles, [renfe])]));
      renderPage();

      const avisos = (await screen.findByText(/oportunidades abiertas hoy, persona a persona$/)).closest("details");
      expect(avisos?.hasAttribute("open")).toBe(abiertos);
    });

    it("a quien no ha puesto sus horas se le abren sin buscarlas, y dice qué tareas no suman", async () => {
      const reparto = conReparto([irene, persona(4, "Pablo", null, [renfe])]);
      const personas = reparto.plan.personas.map((p) => (p.user_id === 4 ? { ...p, horas_semanales: null } : p));
      apiGet.mockResolvedValue({ ...reparto, plan: { ...reparto.plan, personas } });
      renderPage();

      expect(await screen.findByText("Hay tareas que no suman: 2 sin horas")).toBeInTheDocument();
      expect(screen.queryByLabelText("Persona")).toBeNull();
      fireEvent.click(boton("Faltan sus horas"));
      expect(await screen.findByRole("combobox", { name: "Persona" })).toHaveTextContent("Pablo");
      // En el campo, y no en el rótulo del apartado: queda debajo de la tabla y no se veía.
      expect(screen.getByLabelText("Horas semanales")).toHaveFocus();

      // Mirando a otra persona, volver a pulsar lleva a Pablo: si no, sus horas se guardarían en la otra.
      fireEvent.keyDown(screen.getByRole("combobox", { name: "Persona" }), { key: "ArrowDown" });
      fireEvent.click(await screen.findByRole("option", { name: "Irene" }));
      expect(screen.getByRole("combobox", { name: "Persona" })).toHaveTextContent("Irene");
      fireEvent.click(boton("Faltan sus horas"));
      expect(screen.getByRole("combobox", { name: "Persona" })).toHaveTextContent("Pablo");
      expect(screen.getByLabelText("Horas semanales")).toHaveFocus();
    });

    it("sin horas de nadie ni trabajo no dibuja cubos vacíos: dice por dónde empezar y abre los avisos", async () => {
      apiGet.mockResolvedValue(conReparto([persona(1, "Ana", null, [])]));
      renderPage();

      expect(await screen.findByText("Aún no hay horas que repartir.")).toBeInTheDocument();
      expect(screen.getByText(/oportunidades abiertas hoy, persona a persona$/).closest("details")).toHaveAttribute(
        "open",
      );
      expect(screen.queryByRole("list", { name: "Reparto por persona" })).toBeNull();
      fireEvent.click(boton("Poner las horas"));
      expect(await screen.findByRole("combobox", { name: "Persona" })).toBeInTheDocument();
    });
  });
});
