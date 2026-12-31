/**
 * Oferta: qué documentos pide el pliego, quién lleva cada uno y para qué día, y
 * qué falta por comprobar antes de presentar (CU-45, CU-46).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { conPantalla } from "@/test/pantalla";
import { respuesta } from "@/test/respuesta-api";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useParams: () => ({ id: "9" }),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }));

import { CONTROL, DESCARGA, FICHA, montarFicha, pulsar, TEST_LENTO } from "./montar-ficha";

const documento = (clave: string, nombre: string, cambios: object = {}) => ({
  clave,
  nombre,
  descripcion: "",
  huella: `h-${clave}`,
  sobre: "sobre_a",
  subsanable: null,
  listo: false,
  revisar: false,
  marcado_en: null,
  origen: [],
  plantilla: null,
  responsable_name: null,
  responsable_user_id: null,
  tarea_estado: null,
  tarea_id: null,
  tarea_vence: null,
  ...cambios,
});
const kit = (...items: object[]) => ({
  licitacion_id: "2026/0410",
  estado_ficha: "extraida",
  sin_extraccion: false,
  items,
});
const KIT = kit(
  documento("0:deuc", "DEUC", { listo: true, marcado_en: "2026-10-01T09:00:00Z" }),
  documento("1:memoria", "Memoria técnica", {
    sobre: "sobre_b",
    tarea_id: 4,
    tarea_vence: "2026-10-08",
    responsable_user_id: 5,
    responsable_name: "Ana Gómez",
  }),
  documento("2:precio", "Oferta económica", { sobre: "sobre_c" }),
);
/** Del jueves 1 al viernes 9 de octubre de 2026. */
const EN_CURSO = { status: "preparing", decision: "go", tender_deadline: "2026-10-09T12:00:00Z" } as const;

const cuerpos = (fetchMock: ReturnType<typeof montarFicha>["fetchMock"], metodo: string, ruta: string) =>
  fetchMock.mock.calls
    .filter(([url, init]) => String(url).split("?")[0].endsWith(ruta) && init?.method === metodo)
    .map(([, init]) => JSON.parse(String(init?.body)));

const montar = (opciones: Parameters<typeof montarFicha>[0] = {}) =>
  montarFicha({
    url: "?tab=oferta",
    ...opciones,
    pursuit: { ...EN_CURSO, ...opciones.pursuit },
    api: { [`GET ${FICHA}/kit`]: KIT, ...opciones.api },
  });
const sobres = () => screen.findByRole("region", { name: "Kit de presentación" }, DESCARGA);

describe("Oferta", TEST_LENTO, () => {
  beforeEach(() => {
    conPantalla(1440);
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-01T10:00:00Z") });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("dice cuántos documentos faltan y cuántos días de trabajo quedan, y reparte cada uno en su sobre", async () => {
    montar();
    expect(await screen.findByText("Faltan 2 documentos.", {}, DESCARGA)).toBeInTheDocument();
    expect(screen.getByText("Quedan 7 días de trabajo.")).toBeInTheDocument();
    const panel = await sobres();
    const administrativa = await within(panel).findByRole("region", { name: "Sobre A" });
    expect(administrativa).toHaveTextContent("1 de 1 listo");
    expect(within(administrativa).getByRole("checkbox", { name: "DEUC" })).toBeChecked();
    expect(within(panel).getByRole("region", { name: "Sobre B" })).toHaveTextContent("0 de 1 listo");
    expect(within(panel).getByRole("region", { name: "Sobre C" })).toHaveTextContent("Oferta económica");
  });

  it("pone cada documento en el día de su tarea y el que no tiene fecha, en hoy", async () => {
    montar();
    await sobres();
    const dias = within(await screen.findByRole("list", { name: "Días que quedan" })).getAllByRole("listitem");
    expect(dias).toHaveLength(9);
    expect(dias[0]).toHaveTextContent("1 sin fecha");
    expect(dias[7]).toHaveTextContent(/Memoria técnica.*8 oct/);
    expect(dias[8]).toHaveTextContent(/Presentar.*9 oct/);
    fireEvent.click(within(dias[7]).getByRole("button", { name: "Memoria técnica, pendiente" }));
    await waitFor(() => expect(screen.getByRole("checkbox", { name: "Memoria técnica" })).toHaveFocus());
  });

  it("marca un documento con la huella de lo que se leyó", async () => {
    const { fetchMock } = montar({ api: { [`POST ${FICHA}/kit`]: KIT } });
    fireEvent.click(await screen.findByRole("checkbox", { name: "Oferta económica" }, DESCARGA));
    await waitFor(() =>
      expect(cuerpos(fetchMock, "POST", `${FICHA}/kit`)).toEqual([
        { clave: "2:precio", listo: true, huella: "h-2:precio" },
      ]),
    );
  });

  it("reparte un documento: conserva a quien lo lleva y le cambia el día", async () => {
    const { fetchMock } = montar({ api: { [`POST ${FICHA}/kit/responsable`]: KIT } });
    await sobres();
    await pulsar(/^Repartir Memoria técnica: 8\soct, Ana Gómez$/);
    fireEvent.change(await screen.findByLabelText("Para cuándo"), { target: { value: "2026-10-06" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
    await waitFor(() =>
      expect(cuerpos(fetchMock, "POST", `${FICHA}/kit/responsable`)).toEqual([
        { clave: "1:memoria", responsable_user_id: 5, vence: "2026-10-06" },
      ]),
    );
  });

  it("con rol de lectura se ve quién lleva cada documento, sin poder tocarlo", async () => {
    montar({ rol: "viewer" });
    await sobres();
    expect(await screen.findByRole("checkbox", { name: "Memoria técnica" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^Repartir/ })).not.toBeInTheDocument();
  });

  it("antes de presentar, dice lo que bloquea sin repetir los documentos que ya se ven", async () => {
    montar({
      pursuit: { offer_price_eur: 85_800 },
      api: {
        [`GET ${FICHA}/kit/control`]: {
          ...CONTROL,
          requisitos: [{ clave: "1:memoria", nombre: "Memoria técnica", sobre: "sobre_b", listo: false }],
          bloqueos: ["SOBRE B · Memoria técnica: pendiente (Ana Gómez).", "Hay 2 requisitos que no se cumplen."],
          avisos: ["Contrasta la solvencia con el pliego."],
          adjuntos: [{ id: 8, nombre: "oferta-v3.pdf" }],
          historial: [{ oferta_id: 8, firma: true, evidencias: {} }],
        },
      },
    });
    const tarjeta = await screen.findByRole("region", { name: "Antes de presentar" }, DESCARGA);
    expect(await within(tarjeta).findByText("Hay 2 requisitos que no se cumplen.")).toBeInTheDocument();
    expect(tarjeta).not.toHaveTextContent("SOBRE B");
    expect(tarjeta).toHaveTextContent("oferta-v3.pdf");
    expect(tarjeta).toHaveTextContent("Contrasta la solvencia con el pliego.");
    fireEvent.click(within(tarjeta).getByRole("button", { name: /^Oferta prevista/ }));
    expect(await screen.findByRole("tab", { name: /^Precio/, selected: true })).toBeInTheDocument();
  });

  it("si no se pudo comprobar la entrega lo dice, y deja reintentar", async () => {
    const { servidor } = montar({
      api: { [`GET ${FICHA}/kit/control`]: respuesta(500, { detail: "caído" }) },
    });
    const tarjeta = await screen.findByRole("region", { name: "Antes de presentar" }, DESCARGA);
    expect(await within(tarjeta).findByText("No se pudo comprobar la entrega")).toBeInTheDocument();
    servidor.api[`GET ${FICHA}/kit/control`] = CONTROL;
    fireEvent.click(within(tarjeta).getByRole("button", { name: "Reintentar" }));
    expect(await within(tarjeta).findByText("Firma comprobada")).toBeInTheDocument();
  });

  it("desde ahí se abre el control de entrega, más abajo", async () => {
    montar();
    await pulsar("Abrir el control de entrega");
    expect(await screen.findByLabelText("Horas de preventa", {}, DESCARGA)).toBeInTheDocument();
  });

  it("presentada, ya no cuenta días y enseña con qué se presentó", async () => {
    montar({ pursuit: { status: "submitted", submitted_at: "2026-09-30T09:00:00Z" } });
    expect(await screen.findByRole("region", { name: "Con qué se presentó" }, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Días que quedan" })).not.toBeInTheDocument();
  });
});
