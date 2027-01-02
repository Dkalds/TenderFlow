/**
 * CU-49 — las obligaciones de un contrato, desde la cartera. Los hooks son los
 * de verdad y el doble está en el cliente de la API: importa qué se pide y qué
 * se manda.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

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
  useRolActivo: () => (rol.escribe ? "member" : "viewer"),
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
      { id: 12, pursuit_id: 8, licitacion_id: "LIC-8", titulo: "Soporte Oracle", prorrogas_aplicadas: 0 },
    ],
    isPending: false,
    error: null,
    refetch: vi.fn(),
  }),
  useCarteraResumen: () => ({ data: undefined, isPending: false }),
  useCarteraEventos: () => ({ data: [], isPending: false, error: null }),
  usePrepararRenovacion: () => ({ mutate: vi.fn(), isPending: false, error: null }),
}));

import type { Obligacion, ObligacionesContrato } from "@/hooks/use-obligaciones";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import CarteraView from "../_components/cartera-view";

const RUTA = "/api/v1/pursuits/cartera/11/obligaciones";

function obligacion(datos: Partial<Obligacion> = {}): Obligacion {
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

function pintar(query = "?vista=cartera&obligaciones=7") {
  irA(`/oportunidades${query}`);
  render(<CarteraView />, { wrapper: conProveedores() });
}

async function abrir(datos: Partial<ObligacionesContrato>) {
  fetchWithAuth.mockResolvedValue(contrato(datos));
  apiMutate.mockResolvedValue(contrato(datos));
  pintar();
  return within(await screen.findByRole("dialog"));
}

/** Una obligación vigente con el formulario de su revisión abierto. */
async function abrirRevision(vigente: Partial<Obligacion> = {}) {
  const hoja = await abrir({ vigentes: [obligacion(vigente)] });
  fireEvent.click(await hoja.findByRole("button", { name: "Registrar revisión" }));
  return hoja;
}

const seEnvia = (metodo: string, sufijo: string, cuerpo: unknown) =>
  waitFor(() => expect(apiMutate).toHaveBeenCalledWith(metodo, `${RUTA}${sufijo}?organization_id=1`, cuerpo));

beforeEach(() => {
  rol.escribe = true;
});

describe("Obligaciones del contrato", () => {
  it("se abre desde el contrato, deja la URL compartible y al cerrar la limpia", async () => {
    fetchWithAuth.mockResolvedValue(contrato());
    pintar("?vista=cartera");
    fireEvent.click(await screen.findByRole("button", { name: "Añadir obligaciones" }));

    const hoja = await screen.findByRole("dialog", { name: "Obligaciones del contrato" });
    expect(window.location.search).toBe("?vista=cartera&obligaciones=7");
    expect(fetchWithAuth).toHaveBeenCalledWith(`${RUTA}?organization_id=1`);

    fireEvent.keyDown(hoja, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(window.location.search).toBe("?vista=cartera");
  });

  it("al cerrar la de un enlace sigue ese contrato, no el primero de la lista", async () => {
    fetchWithAuth.mockResolvedValue(contrato());
    pintar("?vista=cartera&obligaciones=8");
    fireEvent.keyDown(await screen.findByRole("dialog"), { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByRole("link", { name: "Soporte Oracle" })).toHaveAttribute("href", "/oportunidades/8");
    // Nadie pulsó nada para abrirla: el foco va al botón que la abre, no al principio de la página.
    await waitFor(() => expect(screen.getByRole("button", { name: "Añadir obligaciones" })).toHaveFocus());
  });

  it("propone lo del pliego con su cita, y aceptar o descartar es decisión de quien lo lee", async () => {
    const garantia = { clave: "gar1", tipo: "garantia", titulo: "Garantía definitiva", detalle: null } as const;
    const hoja = await abrir({
      propuestas: [obligacion(), obligacion({ ...garantia, importe_eur: 12500, citas: [] })],
    });
    expect(await hoja.findByText("99,5 % mensual")).toBeInTheDocument();
    expect(hoja.getByText(/12\.500 €/)).toBeInTheDocument();
    expect(hoja.getByText("La ficha no guardó la cita.")).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Ver en el pliego, página 12: Disponibilidad" }));
    expect(screen.getByTestId("pagina-pliego")).toHaveTextContent("LIC-7 p. 12");

    fireEvent.click(hoja.getByRole("button", { name: "Aceptar: Disponibilidad" }));
    await seEnvia("PATCH", "/sla1", { estado: "vigente" });
    await waitFor(() => expect(hoja.getByRole("button", { name: "Descartar: Garantía definitiva" })).toBeEnabled());
    fireEvent.click(hoja.getByRole("button", { name: "Descartar: Garantía definitiva" }));
    await seEnvia("PATCH", "/gar1", { estado: "descartada" });
  });

  it("registra un incumplimiento con su penalización, y no da el resultado por hecho", async () => {
    const hoja = await abrirRevision();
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
    await seEnvia("POST", "/sla1/revisiones", {
      fecha: diaISO(),
      cumple: false,
      nota: "Caída",
      penalizacion_eur: 1500,
      corrige: null,
      proxima_revision: null,
      responsable_user_id: null,
    });
    await waitFor(() => expect(hoja.queryByRole("button", { name: "Guardar revisión" })).not.toBeInTheDocument());
  });

  it("la siguiente revisión sigue siendo de quien la llevaba", async () => {
    const hoja = await abrirRevision({ proxima_revision: diaISO(), responsable_user_id: 4 });
    const proxima_revision = diaISOEnDias(30);
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    fireEvent.change(hoja.getByLabelText("Próxima revisión"), { target: { value: proxima_revision } });
    expect(hoja.getByRole("combobox", { name: "Quién la revisa" })).toHaveTextContent("Ana López");
    fireEvent.click(hoja.getByRole("button", { name: "Guardar revisión" }));
    await seEnvia("POST", "/sla1/revisiones", expect.objectContaining({ proxima_revision, responsable_user_id: 4 }));
  });

  it("avisa si quien la llevaba ya no está en el equipo", async () => {
    const hoja = await abrirRevision({ proxima_revision: diaISO(), responsable_user_id: 99 });
    fireEvent.change(hoja.getByLabelText("Próxima revisión"), { target: { value: diaISOEnDias(30) } });
    expect(hoja.getByText("Quien la llevaba ya no está en el equipo. Elige a otra persona.")).toBeInTheDocument();
  });

  it("sin siguiente fecha no manda a nadie, aunque la llevara alguien", async () => {
    const hoja = await abrirRevision({ proxima_revision: diaISO(), responsable_user_id: 4 });
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    fireEvent.click(hoja.getByRole("button", { name: "Guardar revisión" }));
    await seEnvia(
      "POST",
      "/sla1/revisiones",
      expect.objectContaining({ proxima_revision: null, responsable_user_id: null }),
    );
  });

  it("dice que falta registrar la revisión si solo se completó la tarea", async () => {
    const hoja = await abrir({
      vigentes: [obligacion({ revision_sin_registrar: true, responsable_user_id: 4, responsable_name: "Ana López" })],
    });
    expect(await hoja.findByText(/^Revisión pendiente de registrar: .* · Ana López$/)).toBeInTheDocument();
    expect(hoja.queryByText("Sin próxima revisión")).not.toBeInTheDocument();
    expect(hoja.getByRole("button", { name: "Registrar revisión" })).toBeInTheDocument();
  });

  it("corregir manda otra revisión que señala a la que corrige", async () => {
    const hoja = await abrir({ vigentes: [obligacion({ revisiones: [REVISION] })], penalizaciones_eur: 1500.5 });
    expect(await hoja.findByText("Penalizaciones anotadas: 1.500,50 €")).toBeInTheDocument();
    expect(hoja.getByText("Caída de cuatro horas")).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: /^Corregir la revisión del/ }));
    expect(hoja.getByLabelText("Penalización (€)")).toHaveValue("1500,5");
    // La fecha de la siguiente no es parte de lo que se corrige.
    expect(hoja.queryByLabelText("Próxima revisión")).not.toBeInTheDocument();
    fireEvent.click(hoja.getByRole("button", { name: "Cumple" }));
    fireEvent.click(hoja.getByRole("button", { name: "Guardar corrección" }));
    await seEnvia(
      "POST",
      "/sla1/revisiones",
      expect.objectContaining({ corrige: 90, cumple: true, penalizacion_eur: null, fecha: "2026-08-01" }),
    );
  });

  it("fecha la próxima revisión, y la que ya toca lo dice", async () => {
    const hoja = await abrir({
      vigentes: [
        obligacion({ proxima_revision: diaISOEnDias(-1), responsable_user_id: 4, responsable_name: "Ana López" }),
      ],
    });
    expect(await hoja.findByText(/Toca revisarla: .* · Ana López/)).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Cambiar fecha" }));
    const proxima_revision = diaISOEnDias(30);
    fireEvent.change(hoja.getByLabelText("Próxima revisión"), { target: { value: proxima_revision } });
    fireEvent.click(hoja.getByRole("button", { name: "Guardar fecha" }));
    await seEnvia("PATCH", "/sla1", { estado: "vigente", proxima_revision, responsable_user_id: 4 });
  });

  it("añade a mano la que el pliego no trae", async () => {
    const hoja = await abrir({ estado_ficha: "sin_ficha" });
    expect(await hoja.findByText(/todavía no se ha leído/)).toBeInTheDocument();

    fireEvent.click(hoja.getByRole("button", { name: "Añadir a mano" }));
    expect(hoja.getByRole("button", { name: "Añadir obligación" })).toBeDisabled();
    fireEvent.change(hoja.getByLabelText("Obligación"), { target: { value: "Informe trimestral" } });
    fireEvent.click(hoja.getByRole("button", { name: "Añadir obligación" }));
    await seEnvia("POST", "", {
      tipo: "otra",
      titulo: "Informe trimestral",
      detalle: null,
      importe_eur: null,
      proxima_revision: null,
      responsable_user_id: null,
    });
  });

  it("quien solo lee ve lo mismo sin un solo botón que escriba", async () => {
    rol.escribe = false;
    const hoja = await abrir({
      propuestas: [obligacion({ clave: "p", titulo: "Penalidad por retraso", tipo: "penalidad" })],
      vigentes: [obligacion({ revisiones: [REVISION] })],
      descartadas: [obligacion({ clave: "d", titulo: "Otra", origen: "manual" })],
    });
    expect(await hoja.findByText("Penalidad por retraso")).toBeInTheDocument();
    for (const nombre of [/Aceptar/, /Descartar/, /Registrar/, /fecha/, /Corregir/, /Añadir/, /Recuperar/]) {
      expect(hoja.queryByRole("button", { name: nombre })).not.toBeInTheDocument();
    }
  });

  it("si no se puede cargar lo dice y deja reintentar", async () => {
    fetchWithAuth.mockRejectedValueOnce(new Error("sin red")).mockResolvedValue(contrato());
    pintar();
    const hoja = within(await screen.findByRole("dialog"));
    expect(await hoja.findByText("No se pudieron cargar las obligaciones")).toBeInTheDocument();
    fireEvent.click(hoja.getByRole("button", { name: /Reintentar/ }));
    expect(
      await hoja.findByText("La ficha del pliego no recoge niveles de servicio, penalidades ni garantías."),
    ).toBeInTheDocument();
  });

  it("en la ficha del contrato se ve cómo va cada una, y manda lo que ya toca", async () => {
    const cumplida = { ...REVISION, cumple: true };
    fetchWithAuth.mockResolvedValue(
      contrato({
        vigentes: [
          obligacion({ clave: "a", titulo: "Disponibilidad", revisiones: [cumplida] }),
          obligacion({ clave: "b", titulo: "Garantía", revisiones: [cumplida], proxima_revision: diaISOEnDias(-1) }),
          obligacion({ clave: "c", titulo: "Informe", revisiones: [REVISION] }),
          obligacion({ clave: "d", titulo: "Seguro" }),
        ],
      } as Partial<ObligacionesContrato>),
    );
    pintar("?vista=cartera");
    expect(await screen.findByText("1 de 4")).toBeInTheDocument();
    for (const [titulo, marcha] of [
      ["Disponibilidad", "Al día"],
      ["Garantía", "Toca revisarla"],
      ["Informe", "No se cumple"],
      ["Seguro", "Sin revisar"],
    ]) {
      expect(screen.getByRole("button", { name: new RegExp(titulo) })).toHaveTextContent(marcha);
    }
  });

  it("a quien solo lee no se le ofrece registrar nada desde la ficha", async () => {
    rol.escribe = false;
    fetchWithAuth.mockResolvedValue(contrato({ propuestas: [obligacion()] }));
    pintar("?vista=cartera");
    expect(await screen.findByRole("button", { name: "Ver las obligaciones" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Revisar|Registrar|Añadir/ })).not.toBeInTheDocument();
  });
});
