import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import escrita from "@/test/fixtures/pursuit-pregunta.json";
import preguntas from "@/test/fixtures/pursuit-preguntas.json";
import { escrituras, pedidas, respuesta, servir } from "@/test/respuesta-api";

/** CU-48 — preguntas al órgano: propuestas con sus dos partes, estados y plazo. */
const h = vi.hoisted(() => ({ puedeEscribir: true, copiar: vi.fn(() => Promise.resolve()), guardar: vi.fn() }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 21,
  usePuedeEscribir: () => h.puedeEscribir,
}));
vi.mock("@/lib/portapapeles", () => ({ copiarAlPortapapeles: h.copiar }));
vi.mock("@/lib/export", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/export")>()),
  guardarFichero: h.guardar,
}));

import { PreguntasOrganoPanel } from "@/components/pursuits/preguntas-organo";
import {
  textoDeBorradores,
  type CambiosPregunta,
  type PreguntaOrgano,
  type PreguntasOrgano,
} from "@/hooks/use-preguntas-organo";

const DATOS = preguntas as unknown as PreguntasOrgano;
const [BORRADOR, ENVIADA] = DATOS.preguntas as PreguntaOrgano[];
const documento = (id: number, filename: string) => ({
  id,
  tipo: "legal",
  filename,
  uri: `https://ejemplo.test/${id}`,
  status: "extracted",
  created_at: "2027-01-01T00:00:00Z",
});
const DOCUMENTOS = { id_externo: "EXP-1", items: [documento(11, "PCAP.pdf"), documento(12, "Nota.pdf")] };

function montar(cambios: Partial<PreguntasOrgano> = {}, status?: number) {
  const fetch = servir((url, metodo, init) => {
    if (url.endsWith("/documentos")) return DOCUMENTOS;
    if (!url.includes("/preguntas")) return respuesta(404, { detail: `sin doble para ${url}` });
    if (metodo === "GET") return status ? respuesta(status, { detail: "Fallo" }) : { ...DATOS, ...cambios };
    // Una escritura devuelve su pregunta con lo que se le pidió, no la lista.
    const { texto, estado } = JSON.parse(String(init?.body)) as CambiosPregunta;
    const clave = decodeURIComponent(/\/preguntas\/([^?]+)/.exec(url)?.[1] ?? "");
    const previa = DATOS.preguntas?.find((pregunta) => pregunta.clave === clave) ?? escrita;
    return { ...previa, ...(texto ? { texto } : {}), ...(estado ? { estado } : {}) };
  });
  renderConQuery(<PreguntasOrganoPanel pursuitId={7} licitacionId="EXP-1" />);
  return fetch;
}

/** La primera escritura que salió por `fetch` con ese método: ruta y cuerpo. */
async function escritura(fetch: ReturnType<typeof servir>, metodo: string) {
  const buscar = () => escrituras(fetch).find(([m]) => m === metodo);
  await waitFor(() => expect(buscar()).toBeDefined());
  const [, url, cuerpo] = buscar()!;
  return { url, cuerpo };
}

const filaDe = (texto: string) => within(screen.getByText(texto).closest("li")!);
const pulsar = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const escribir = (campo: string, value: string) =>
  fireEvent.change(screen.getByLabelText(campo), { target: { value } });

beforeEach(() => {
  h.puedeEscribir = true;
});

describe("PreguntasOrganoPanel", () => {
  it("enseña el plazo y las dos partes de lo que no cuadra", async () => {
    montar();
    expect(await screen.findByText(/Puedes preguntar hasta el/)).toBeInTheDocument();
    const propuestas = within(screen.getByRole("region", { name: "Lo que no cuadra en el pliego" }));
    expect(propuestas.getByText("PCAP.pdf")).toBeInTheDocument();
    expect(propuestas.getByRole("button", { name: "página 9" })).toBeInTheDocument();
    expect(propuestas.getByText("Fecha límite: 25/01/2027")).toBeInTheDocument();
  });

  it("descarta una propuesta sin añadirla a las preguntas", async () => {
    const fetch = montar();
    fireEvent.click(await screen.findByRole("button", { name: /^Descartar:/ }));
    const { url, cuerpo } = await escritura(fetch, "POST");
    expect(url).toContain("/api/v1/pursuits/7/preguntas?organization_id=21");
    expect(cuerpo).toEqual({ propuesta: "p:fecha_limite:def", descartar: true });
  });

  it("añade una propuesta por su clave, sin mandar el texto", async () => {
    const fetch = montar();
    fireEvent.click(await screen.findByRole("button", { name: /^Añadir a las preguntas/ }));
    const { url, cuerpo } = await escritura(fetch, "POST");
    expect(url).toContain("/api/v1/pursuits/7/preguntas?organization_id=21");
    expect(cuerpo).toEqual({ propuesta: "p:fecha_limite:def", descartar: false });
    // Pasa de propuesta a pregunta sin volver a pedir la lista, que relee el pliego.
    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "Lo que no cuadra en el pliego" })).not.toBeInTheDocument(),
    );
    const equipo = within(screen.getByRole("region", { name: "Preguntas del equipo" }));
    expect(equipo.getByText("¿Cuál de las dos fechas es la válida?")).toBeInTheDocument();
    expect(equipo.getByText("¿Se puede visitar la sede?")).toBeInTheDocument();
    expect(pedidas(fetch, "/preguntas").filter((p) => !p.startsWith("POST"))).toHaveLength(1);
  });

  it("anota una duda propia y vacía el campo", async () => {
    const fetch = montar();
    const campo = await screen.findByLabelText("Anotar una duda");
    expect(screen.getByRole("button", { name: "Anotar" })).toBeDisabled();
    escribir("Anotar una duda", "¿Hay visita?");
    pulsar("Anotar");
    expect((await escritura(fetch, "POST")).cuerpo).toEqual({ texto: "¿Hay visita?" });
    await waitFor(() => expect(campo).toHaveValue(""));
  });

  it("registra el envío con su fecha, que no puede ser futura", async () => {
    const fetch = montar();
    fireEvent.click(await screen.findByRole("button", { name: "Ya la he enviado" }));
    expect(screen.getByLabelText("Enviada el")).toHaveFocus();
    expect(screen.getByText(/Desde aquí no se envía nada/)).toBeInTheDocument();
    escribir("Enviada el", diaISOEnDias(1));
    expect(screen.getByRole("button", { name: "Guardar envío" })).toBeDisabled();
    escribir("Enviada el", diaISO());
    pulsar("Guardar envío");
    const { url, cuerpo } = await escritura(fetch, "PATCH");
    expect(url).toContain("/preguntas/m%3A1?");
    expect(cuerpo).toEqual({ estado: "enviada", enviada_el: diaISO() });
    // Guardado: el formulario se cierra.
    await waitFor(() => expect(screen.queryByLabelText("Enviada el")).not.toBeInTheDocument());
  });

  it("no guarda una respuesta vacía ni anterior al envío", async () => {
    const fetch = montar({ preguntas: [{ ...ENVIADA, enviada_el: diaISOEnDias(-2) }] });
    fireEvent.click(await screen.findByRole("button", { name: "Registrar respuesta" }));
    expect(screen.getByRole("button", { name: "Guardar respuesta" })).toBeDisabled();
    escribir("Qué ha contestado el órgano", "120.000 €");
    escribir("Respondida el", diaISOEnDias(-3));
    expect(screen.getByText("La respuesta no puede ser anterior al envío.")).toBeInTheDocument();
    escribir("Respondida el", diaISO());
    pulsar("Guardar respuesta");
    expect((await escritura(fetch, "PATCH")).cuerpo).toEqual({
      estado: "respondida",
      respuesta: "120.000 €",
      respondida_el: diaISO(),
      documento_id: null,
    });
  });

  it("enlaza el documento en el que contestó el órgano", async () => {
    montar({ preguntas: [{ ...ENVIADA, estado: "respondida", respondida_el: "2027-01-06", documento_id: 12 }] });
    expect(await screen.findByRole("link", { name: /Nota\.pdf/ })).toHaveAttribute("href", "https://ejemplo.test/12");
  });

  it("guarda el texto editado de un borrador", async () => {
    const fetch = montar();
    await screen.findByText("¿Se puede visitar la sede?");
    const fila = filaDe("¿Se puede visitar la sede?");
    fireEvent.click(fila.getByRole("button", { name: "Editar" }));
    fireEvent.change(fila.getByLabelText("Pregunta"), { target: { value: "¿Cuándo es la visita?" } });
    fireEvent.click(fila.getByRole("button", { name: "Guardar" }));
    const { url, cuerpo } = await escritura(fetch, "PATCH");
    expect(url).toContain("/preguntas/m%3A1?");
    expect(cuerpo).toEqual({ texto: "¿Cuándo es la visita?" });
    // Guardado: el formulario se cierra y la fila enseña el texto nuevo.
    await waitFor(() => expect(screen.queryByLabelText("Pregunta")).not.toBeInTheDocument());
    expect(screen.getByText("¿Cuándo es la visita?")).toBeInTheDocument();
  });

  it("descarta un borrador", async () => {
    const fetch = montar();
    await screen.findByText("¿Se puede visitar la sede?");
    fireEvent.click(filaDe("¿Se puede visitar la sede?").getByRole("button", { name: "Descartar" }));
    const { url, cuerpo } = await escritura(fetch, "PATCH");
    expect(url).toContain("/preguntas/m%3A1?");
    expect(cuerpo).toEqual({ estado: "descartada" });
  });

  it("cancelar la edición conserva el borrador, y una descartada se recupera", async () => {
    const fetch = montar();
    await screen.findByText("¿Se puede visitar la sede?");
    const fila = filaDe("¿Se puede visitar la sede?");
    fireEvent.click(fila.getByRole("button", { name: "Editar" }));
    fireEvent.change(fila.getByLabelText("Pregunta"), { target: { value: "¿Cuándo es la visita?" } });
    fireEvent.click(fila.getByRole("button", { name: "Cancelar" }));
    expect(screen.getByText("¿Se puede visitar la sede?")).toBeInTheDocument();
    fireEvent.click(filaDe("Esta ya no interesa").getByRole("button", { name: "Volver a borrador" }));
    const { url, cuerpo } = await escritura(fetch, "PATCH");
    expect(url).toContain("/preguntas/m%3A2?");
    expect(cuerpo).toEqual({ estado: "borrador" });
    // La recuperada cambia en su sitio: ya no queda ninguna descartada.
    await waitFor(() => expect(screen.queryByText(/^Descartadas/)).not.toBeInTheDocument());
    expect(screen.getAllByText("Esta ya no interesa")).toHaveLength(1);
  });

  it("copia y descarga solo los borradores, y enlaza el expediente publicado", async () => {
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Copiar los borradores" }));
    expect(h.copiar).toHaveBeenCalledWith("¿Se puede visitar la sede?", "Borradores copiados");
    pulsar("Descargar en texto");
    expect(h.guardar).toHaveBeenCalledWith("preguntas-al-organo.txt", expect.any(Blob));
    expect(screen.getByRole("link", { name: /Abrir el expediente publicado/ })).toHaveAttribute(
      "href",
      "https://contrataciondelestado.es/expediente/1",
    );
  });

  it("con permiso de lectura no ofrece escribir", async () => {
    h.puedeEscribir = false;
    montar();
    await screen.findByText("¿Se puede visitar la sede?");
    for (const name of [/^Añadir/, /^Descartar/, "Anotar", "Editar", "Ya la he enviado", "Registrar respuesta"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(screen.getAllByRole("button", { name: "Copiar" })).toHaveLength(2);
  });

  it.each([
    ["extraida", false, "La ficha del pliego no lo recoge"],
    ["sin_ficha", false, "aún no está extraída"],
    // Si no se pudo leer el pliego, no se sabe qué recoge la ficha ni si está.
    ["extraida", true, "No se ha podido leer el pliego"],
    ["sin_ficha", true, "No se ha podido leer el pliego"],
  ] as const)(
    "sin plazo dice por qué: ficha %s, revisión fallida %s",
    async (estado_ficha, revision_fallida, frase) => {
      montar({ plazo: null, estado_ficha, revision_fallida, propuestas: [] });
      expect((await screen.findByText(/Plazo para preguntar: sin dato/)).textContent).toContain(frase);
    },
  );

  it("dice que la revisión ha fallado y que no hay preguntas", async () => {
    montar({ plazo: null, estado_ficha: "sin_ficha", revision_fallida: true, propuestas: [], preguntas: [] });
    expect(await screen.findByText("No se ha podido revisar el pliego")).toBeInTheDocument();
    expect(screen.getByText("El equipo no ha anotado ninguna pregunta.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Copiar los borradores" })).not.toBeInTheDocument();
  });

  it.each<[string, Partial<PreguntasOrgano>, RegExp[]]>([
    ["vencido se avisa", { plazo_vencido: true }, [/El plazo para preguntar acabó el/]],
    [
      "sin fecha concreta no inventa una y da el texto del pliego",
      { plazo: { fecha: null, texto: "Hasta seis días antes del fin del plazo.", cita: null } },
      [/sin una fecha concreta/, /^«Hasta seis días antes del fin del plazo\.»$/],
    ],
    [
      "calculado dice de qué sale",
      {
        plazo: { fecha: "2027-01-14", explicacion: "Calculada: 6 días naturales antes.", texto: "Hasta…", cita: null },
      },
      [/Puedes preguntar hasta el/, /Calculada: 6 días naturales antes/],
    ],
  ])("un plazo %s", async (_caso, cambios, textos) => {
    montar(cambios);
    await screen.findByRole("region", { name: "Preguntas del equipo" });
    for (const texto of textos) expect(screen.getByText(texto)).toBeInTheDocument();
  });

  it("si la lista no carga lo dice y deja reintentar", async () => {
    montar({}, 500);
    expect(await screen.findByText("No se pudieron cargar las preguntas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });
});

it("textoDeBorradores numera si hay varios y no incluye los enviados", () => {
  expect(textoDeBorradores([ENVIADA])).toBe("");
  expect(textoDeBorradores([BORRADOR, ENVIADA, { ...BORRADOR, texto: "¿Otra?" }])).toBe(
    "1. ¿Se puede visitar la sede?\n\n2. ¿Otra?",
  );
});
