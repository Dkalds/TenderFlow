/**
 * Oferta: qué documentos pide el pliego, quién lleva cada uno y para qué día, y
 * qué falta por comprobar antes de presentar (CU-45, CU-46).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { conPantalla } from "@/test/pantalla";
import PENDIENTE from "@/test/fixtures/pursuit-adjunto-revision.json";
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

  describe("Revisar documento (CU-64)", () => {
    const CITA = { documento_id: 3, page_number: 14, quote: "no excederá de 20 páginas", ocr: false };
    const revision = (cambios: object = {}) => ({ ...PENDIENTE, estado: "hecha", paginas: 24, ...cambios });
    const hallazgo = (gravedad: string, titulo: string, cambios: object = {}) => ({
      comprobacion: "sobre",
      gravedad,
      titulo,
      detalle: "Revísalo antes de firmar.",
      citas: [],
      mas: 0,
      pliego: [],
      ...cambios,
    });
    const control = (documento: object | null, cambios: object = {}) => ({
      ...CONTROL,
      ia_documentos: false,
      adjuntos: [
        { id: 8, nombre: "sobre-c.pdf", documento: null },
        { id: 9, nombre: "memoria.pdf", documento },
      ],
      ...cambios,
    });
    const abrir = async () => {
      await pulsar(/^Revisar documento/);
      return screen.getByRole("region", { name: "Revisar documento" });
    };
    const REVISION = "/api/v1/pursuits/adjuntos/9/revision";

    it("pide la revisión del documento elegido y avisa mientras se hace", async () => {
      const { servidor, fetchMock } = montar({
        api: {
          [`GET ${FICHA}/kit/control`]: control(null),
          [`POST ${REVISION}`]: () => {
            servidor.api[`GET ${FICHA}/kit/control`] = control(PENDIENTE);
            return PENDIENTE;
          },
        },
      });
      const panel = await abrir();
      fireEvent.change(await within(panel).findByLabelText("Documento", {}, DESCARGA), { target: { value: "9" } });
      expect(within(panel).queryByRole("checkbox")).not.toBeInTheDocument();
      fireEvent.click(within(panel).getByRole("button", { name: "Revisar documento" }));
      expect(await within(panel).findByText("Revisando el documento…")).toBeInTheDocument();
      expect(cuerpos(fetchMock, "POST", REVISION)).toEqual([{ sobre: "juicio_valor", con_ia: false }]);
      expect(within(panel).getByRole("button", { name: "Revisar documento" })).toBeDisabled();
    });

    it("enseña lo encontrado de más a menos grave, con su página, y lo que no se miró", async () => {
      montar({
        api: {
          [`GET ${FICHA}/kit/control`]: control(
            revision({
              revisar: true,
              hallazgos: [
                hallazgo("exclusion", "Aparece tu precio: 85.800,00 €", {
                  citas: [{ pagina: 12, cita: "por 85.800 euros" }],
                  mas: 2,
                }),
                hallazgo("puntos", "El documento pasa de 20 páginas", { comprobacion: "extension", pliego: [CITA] }),
              ],
              criterios: [
                {
                  nombre: "Plan de trabajo",
                  estado: "tratado",
                  cita: { pagina: 5, cita: "El plan" },
                  con_ia: false,
                  pliego: CITA,
                },
                { nombre: "Gestión de riesgos", estado: "no_encontrado", cita: null, con_ia: false, pliego: null },
              ],
              sin_mirar: ["La letra y el interlineado."],
            }),
          ),
        },
      });
      const panel = await abrir();
      // Sin elegir, el que ya se revisó, aunque no sea el primero.
      expect(await within(panel).findByLabelText("Documento", {}, DESCARGA)).toHaveValue("9");
      expect(within(panel).getByText("Revísalo otra vez")).toBeInTheDocument();
      expect(
        within(panel)
          .getAllByRole("heading")
          .map((titulo) => titulo.textContent),
      ).toEqual([
        "Puede dejarte fuera",
        "Puede costarte puntos",
        "Criterios de juicio de valor",
        "Lo que no hemos podido mirar",
      ]);
      expect(panel).toHaveTextContent("Tu documento · página 12: «por 85.800 euros»Y en otras 2 páginas.");
      expect(panel).toHaveTextContent("Lo tratas en la página 5");
      expect(panel).toHaveTextContent("No lo encontramos");
      expect(
        within(panel).getByRole("button", { name: "Ver la cita de Plan de trabajo en el pliego, página 14" }),
      ).toBeInTheDocument();
    });

    it("sin hallazgos no dice que la oferta esté bien", async () => {
      montar({ api: { [`GET ${FICHA}/kit/control`]: control(revision()) } });
      const panel = await abrir();
      expect(
        await within(panel).findByText(/Eso no significa que la oferta esté bien\./, {}, DESCARGA),
      ).toBeInTheDocument();
    });

    it("solo manda el texto a la IA si se marca, y nunca el sobre de precio", async () => {
      const { fetchMock } = montar({
        api: {
          [`GET ${FICHA}/kit/control`]: control(revision(), { ia_documentos: true }),
          [`POST ${REVISION}`]: PENDIENTE,
        },
      });
      const panel = await abrir();
      fireEvent.click(await within(panel).findByRole("checkbox", { name: /proveedor de IA/ }, DESCARGA));
      fireEvent.change(within(panel).getByLabelText("Sobre en el que va"), { target: { value: "formulas" } });
      expect(within(panel).queryByRole("checkbox")).not.toBeInTheDocument();
      fireEvent.click(within(panel).getByRole("button", { name: "Revisar otra vez" }));
      await waitFor(() => expect(cuerpos(fetchMock, "POST", REVISION)).toEqual([{ sobre: "formulas", con_ia: false }]));
    });

    it("si falla lo dice; con rol de lectura se ve el resultado, sin poder pedir otro", async () => {
      montar({
        rol: "viewer",
        api: { [`GET ${FICHA}/kit/control`]: control(revision({ estado: "error", error: "El PDF está cifrado." })) },
      });
      const panel = await abrir();
      expect(await within(panel).findByText("El PDF está cifrado.", {}, DESCARGA)).toBeInTheDocument();
      expect(within(panel).queryByRole("button", { name: /^Revisar (documento|otra vez)$/ })).not.toBeInTheDocument();
    });

    it("sin adjuntos dice qué subir", async () => {
      montar();
      const panel = await abrir();
      expect(await within(panel).findByText("No hay documentos que revisar.", {}, DESCARGA)).toBeInTheDocument();
    });
  });

  it("presentada, ya no cuenta días y enseña con qué se presentó", async () => {
    montar({ pursuit: { status: "submitted", submitted_at: "2026-09-30T09:00:00Z" } });
    expect(await screen.findByRole("region", { name: "Con qué se presentó" }, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Días que quedan" })).not.toBeInTheDocument();
  });
});
