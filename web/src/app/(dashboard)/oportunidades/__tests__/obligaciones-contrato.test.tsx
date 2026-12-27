/**
 * CU-49 — las obligaciones de un contrato, desde la cartera.
 *
 * Los hooks son los de verdad y el doble está en el cliente de la API: lo que
 * importa es qué se pide y qué se manda. Fija que la hoja se abre desde la fila
 * y desde la URL (es como llega la agenda), que nada del pliego entra en
 * seguimiento sin aceptarlo, que cada obligación dice de dónde sale, y que
 * quien solo lee no ve con qué escribir.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const { fetchWithAuth, apiMutate, rol } = vi.hoisted(() => ({
  fetchWithAuth: vi.fn(),
  apiMutate: vi.fn(),
  rol: { escribe: true },
}));

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/analytics", async (original) => ({
  ...(await original<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("@/lib/api-client", async (original) => ({
  ...(await original<typeof import("@/lib/api-client")>()),
  fetchWithAuth,
  apiMutate,
}));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 1,
  usePuedeEscribir: () => rol.escribe,
  useOrganizationMembers: () => ({ data: [{ user_id: 4, display_name: "Ana López", email: null }] }),
}));
vi.mock("@/components/pliego/pagina-pliego-dialog", () => ({
  PaginaPliegoDialog: (props: { licitacionId: string; cita: { page_number: number } }) => (
    <div data-testid="pagina-pliego">
      {props.licitacionId} p. {props.cita.page_number}
    </div>
  ),
}));
vi.mock("@/hooks/use-cartera", () => ({
  useCartera: () => ({
    data: [
      { id: 11, pursuit_id: 7, licitacion_id: "LIC-7", titulo: "Mantenimiento SAP", prorrogas_aplicadas: 0 },
    ],
    isPending: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCarteraResumen: () => ({ data: undefined, isPending: false }),
  useCarteraEventos: () => ({ data: [], isPending: false, error: null }),
  usePrepararRenovacion: () => ({ mutate: vi.fn(), isPending: false, error: null }),
}));

import { TooltipProvider } from "@/components/ui/tooltip";
import type { Obligacion, ObligacionesContrato } from "@/hooks/use-obligaciones";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import { irA } from "@/test/navegacion-superficial";
import CarteraView from "../_components/cartera-view";

const RUTA = "/api/v1/pursuits/cartera/11/obligaciones";

function obligacion(datos: Partial<Obligacion>): Obligacion {
  return {
    clave: "sla1",
    tipo: "nivel_servicio",
    titulo: "Disponibilidad",
    detalle: "99,5 % mensual",
    importe_eur: null,
    origen: "pliego",
    citas: [{ document_id: 3, page_number: 12, quote: "La disponibilidad será del 99,5 %" }],
    revisiones: [],
    proxima_revision: null,
    responsable_user_id: null,
    responsable_name: null,
    ...datos,
  } as Obligacion;
}

function contrato(datos: Partial<ObligacionesContrato> = {}): ObligacionesContrato {
  return {
    cartera_id: 11,
    licitacion_id: "LIC-7",
    estado_ficha: "extraida",
    propuestas: [],
    vigentes: [],
    descartadas: [],
    penalizaciones_eur: null,
    ...datos,
  } as ObligacionesContrato;
}

const REVISION = {
  id: 90,
  fecha: "2026-08-01",
  cumple: false,
  nota: "Caída de cuatro horas",
  penalizacion_eur: 1500.5,
  registrada_por: "Ana López",
  corregida: false,
};

async function abrir(datos: ObligacionesContrato) {
  fetchWithAuth.mockResolvedValue(datos);
  apiMutate.mockResolvedValue(datos);
  irA("/oportunidades?vista=cartera&obligaciones=7");
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={cliente}>
      <TooltipProvider>
        <CarteraView />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return within(await screen.findByRole("dialog"));
}

beforeEach(() => {
  vi.clearAllMocks();
  rol.escribe = true;
});

describe("Obligaciones del contrato", () => {
  it("se abre desde la fila, deja la URL compartible y al cerrar la limpia", async () => {
    fetchWithAuth.mockResolvedValue(contrato());
    irA("/oportunidades?vista=cartera");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <CarteraView />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Obligaciones de Mantenimiento SAP" }));

    const hoja = await screen.findByRole("dialog", { name: "Obligaciones del contrato" });
    expect(window.location.search).toBe("?vista=cartera&obligaciones=7");
    expect(fetchWithAuth).toHaveBeenCalledWith(`${RUTA}?organization_id=1`);

    fireEvent.keyDown(hoja, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(window.location.search).toBe("?vista=cartera");
  });

  it("propone lo del pliego con su cita, y aceptar o descartar es decisión de quien lo lee", async () => {
    const hoja = await abrir(
      contrato({
        propuestas: [
          obligacion({}),
          obligacion({
            clave: "gar1",
            tipo: "garantia",
            titulo: "Garantía definitiva",
            detalle: null,
            importe_eur: 12500,
            citas: [],
          }),
        ],
      }),
    );
    expect(await hoja.findByText("99,5 % mensual")).toBeInTheDocument();
    expect(hoja.getByText(/12\.500 €/)).toBeInTheDocument();
    expect(hoja.getByText("La ficha no guardó la cita.")).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Ver en el pliego, página 12: Disponibilidad" }));
    expect(screen.getByTestId("pagina-pliego")).toHaveTextContent("LIC-7 p. 12");

    fireEvent.click(hoja.getByRole("button", { name: "Aceptar: Disponibilidad" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PATCH", `${RUTA}/sla1?organization_id=1`, { estado: "vigente" }),
    );
    await waitFor(() =>
      expect(hoja.getByRole("button", { name: "Descartar: Garantía definitiva" })).toBeEnabled(),
    );
    fireEvent.click(hoja.getByRole("button", { name: "Descartar: Garantía definitiva" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PATCH", `${RUTA}/gar1?organization_id=1`, { estado: "descartada" }),
    );
  });

  it("registra un incumplimiento con su penalización, y no da el resultado por hecho", async () => {
    const hoja = await abrir(contrato({ vigentes: [obligacion({})] }));
    fireEvent.click(await hoja.findByRole("button", { name: "Registrar revisión" }));

    const guardar = hoja.getByRole("button", { name: "Guardar revisión" });
    expect(guardar).toBeDisabled();
    // La penalización solo se pregunta si no cumple.
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    expect(hoja.queryByLabelText("Penalización (€)")).not.toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "No cumple" }));
    fireEvent.change(hoja.getByLabelText("Penalización (€)"), { target: { value: "mucho" } });
    fireEvent.click(guardar);
    expect(hoja.getByText(/Escribe un importe en euros/)).toBeInTheDocument();
    expect(apiMutate).not.toHaveBeenCalled();

    // «1.500» son mil quinientos, no uno y medio.
    fireEvent.change(hoja.getByLabelText("Penalización (€)"), { target: { value: "1.500" } });
    fireEvent.change(hoja.getByLabelText("Nota"), { target: { value: " Caída " } });
    fireEvent.click(guardar);
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", `${RUTA}/sla1/revisiones?organization_id=1`, {
        fecha: diaISO(),
        cumple: false,
        nota: "Caída",
        penalizacion_eur: 1500,
        corrige: null,
        proxima_revision: null,
        responsable_user_id: null,
      }),
    );
    await waitFor(() =>
      expect(hoja.queryByRole("button", { name: "Guardar revisión" })).not.toBeInTheDocument(),
    );
  });

  it("la siguiente revisión sigue siendo de quien la llevaba", async () => {
    const hoja = await abrir(
      contrato({ vigentes: [obligacion({ proxima_revision: diaISO(), responsable_user_id: 4 })] }),
    );
    fireEvent.click(await hoja.findByRole("button", { name: "Registrar revisión" }));
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    const fecha = diaISOEnDias(30);
    fireEvent.change(hoja.getByLabelText("Próxima revisión"), { target: { value: fecha } });
    expect(hoja.getByRole("combobox", { name: "Quién la revisa" })).toHaveTextContent("Ana López");
    fireEvent.click(hoja.getByRole("button", { name: "Guardar revisión" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith(
        "POST",
        `${RUTA}/sla1/revisiones?organization_id=1`,
        expect.objectContaining({ proxima_revision: fecha, responsable_user_id: 4 }),
      ),
    );
  });

  it("avisa si quien la llevaba ya no está en el equipo", async () => {
    const hoja = await abrir(
      contrato({ vigentes: [obligacion({ proxima_revision: diaISO(), responsable_user_id: 99 })] }),
    );
    fireEvent.click(await hoja.findByRole("button", { name: "Registrar revisión" }));
    fireEvent.change(hoja.getByLabelText("Próxima revisión"), { target: { value: diaISOEnDias(30) } });
    expect(
      hoja.getByText("Quien la llevaba ya no está en el equipo. Elige a otra persona."),
    ).toBeInTheDocument();
  });

  it("sin siguiente fecha no manda a nadie, aunque la llevara alguien", async () => {
    const hoja = await abrir(
      contrato({ vigentes: [obligacion({ proxima_revision: diaISO(), responsable_user_id: 4 })] }),
    );
    fireEvent.click(await hoja.findByRole("button", { name: "Registrar revisión" }));
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    fireEvent.click(hoja.getByRole("button", { name: "Guardar revisión" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith(
        "POST",
        `${RUTA}/sla1/revisiones?organization_id=1`,
        expect.objectContaining({ proxima_revision: null, responsable_user_id: null }),
      ),
    );
  });

  it("dice que falta registrar la revisión si solo se completó la tarea", async () => {
    const hoja = await abrir(
      contrato({
        vigentes: [
          obligacion({ revision_sin_registrar: true, responsable_user_id: 4, responsable_name: "Ana López" }),
        ],
      }),
    );
    expect(
      await hoja.findByText(/^Revisión pendiente de registrar: .* · Ana López$/),
    ).toBeInTheDocument();
    expect(hoja.queryByText("Sin próxima revisión")).not.toBeInTheDocument();
    expect(hoja.getByRole("button", { name: "Registrar revisión" })).toBeInTheDocument();
  });

  it("corregir manda otra revisión que señala a la que corrige", async () => {
    const hoja = await abrir(
      contrato({ vigentes: [obligacion({ revisiones: [REVISION] })], penalizaciones_eur: 1500.5 }),
    );
    expect(await hoja.findByText("Penalizaciones anotadas: 1.500,50 €")).toBeInTheDocument();
    expect(hoja.getByText("Caída de cuatro horas")).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: /^Corregir la revisión del/ }));
    expect(hoja.getByLabelText("Penalización (€)")).toHaveValue("1500,5");
    // La fecha de la siguiente no es parte de lo que se corrige.
    expect(hoja.queryByLabelText("Próxima revisión")).not.toBeInTheDocument();
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    fireEvent.click(hoja.getByRole("button", { name: "Guardar corrección" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith(
        "POST",
        `${RUTA}/sla1/revisiones?organization_id=1`,
        expect.objectContaining({ corrige: 90, cumple: true, penalizacion_eur: null, fecha: "2026-08-01" }),
      ),
    );
  });

  it("fecha la próxima revisión, y la que ya toca lo dice", async () => {
    const hoja = await abrir(
      contrato({
        vigentes: [obligacion({ proxima_revision: diaISOEnDias(-1), responsable_user_id: 4, responsable_name: "Ana López" })],
      }),
    );
    expect(await hoja.findByText(/Toca revisarla: .* · Ana López/)).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Cambiar fecha" }));
    const fecha = diaISOEnDias(30);
    fireEvent.change(hoja.getByLabelText("Próxima revisión"), { target: { value: fecha } });
    fireEvent.click(hoja.getByRole("button", { name: "Guardar fecha" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("PATCH", `${RUTA}/sla1?organization_id=1`, {
        estado: "vigente",
        proxima_revision: fecha,
        responsable_user_id: 4,
      }),
    );
  });

  it("añade a mano la que el pliego no trae", async () => {
    const hoja = await abrir(contrato({ estado_ficha: "sin_ficha" }));
    expect(await hoja.findByText(/todavía no se ha leído/)).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Añadir a mano" }));
    expect(hoja.getByRole("button", { name: "Añadir obligación" })).toBeDisabled();
    fireEvent.change(hoja.getByLabelText("Obligación"), { target: { value: "Informe trimestral" } });
    fireEvent.click(hoja.getByRole("button", { name: "Añadir obligación" }));
    await waitFor(() =>
      expect(apiMutate).toHaveBeenCalledWith("POST", `${RUTA}?organization_id=1`, {
        tipo: "otra",
        titulo: "Informe trimestral",
        detalle: null,
        importe_eur: null,
        proxima_revision: null,
        responsable_user_id: null,
      }),
    );
  });

  it("quien solo lee ve lo mismo sin un solo botón que escriba", async () => {
    rol.escribe = false;
    const hoja = await abrir(
      contrato({
        propuestas: [obligacion({ clave: "p", titulo: "Penalidad por retraso", tipo: "penalidad" })],
        vigentes: [obligacion({ revisiones: [REVISION] })],
        descartadas: [obligacion({ clave: "d", titulo: "Otra", origen: "manual" })],
      }),
    );
    expect(await hoja.findByText("Penalidad por retraso")).toBeInTheDocument();
    for (const nombre of [/Aceptar/, /Descartar/, /Registrar/, /fecha/, /Corregir/, /Añadir/, /Recuperar/]) {
      expect(hoja.queryByRole("button", { name: nombre })).not.toBeInTheDocument();
    }
  });

  it("si no se puede cargar lo dice y deja reintentar", async () => {
    fetchWithAuth.mockRejectedValueOnce(new Error("sin red"));
    irA("/oportunidades?vista=cartera&obligaciones=7");
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider>
          <CarteraView />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("No se pudieron cargar las obligaciones")).toBeInTheDocument();
    fetchWithAuth.mockResolvedValue(contrato());
    fireEvent.click(screen.getByRole("button", { name: /Reintentar/ }));
    expect(
      await screen.findByText("La ficha del pliego no recoge niveles de servicio, penalidades ni garantías."),
    ).toBeInTheDocument();
  });
});
