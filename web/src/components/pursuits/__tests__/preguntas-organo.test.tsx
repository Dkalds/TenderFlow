import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { fetchPorRuta, renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import { diaISO, diaISOEnDias } from "@/lib/utils";
import { jsonResponse } from "@/hooks/__tests__/fetch-call";
import escrita from "@/test/fixtures/pursuit-pregunta.json";
import preguntas from "@/test/fixtures/pursuit-preguntas.json";

/** CU-48 — preguntas al órgano: propuestas con sus dos partes, estados y plazo. */
const rol = vi.hoisted(() => ({ puedeEscribir: true }));
vi.mock("@/hooks/use-organization", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/use-organization")>();
  return { ...actual, useActiveOrganizationId: () => 21, usePuedeEscribir: () => rol.puedeEscribir };
});
const copiar = vi.hoisted(() => vi.fn(() => Promise.resolve()));
vi.mock("@/lib/portapapeles", () => ({ copiarAlPortapapeles: copiar }));
const guardar = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/export")>()),
  guardarFichero: guardar,
}));

import { PreguntasOrganoPanel } from "@/components/pursuits/preguntas-organo";
import {
  textoDeBorradores,
  type CambiosPregunta,
  type PreguntaOrgano,
  type PreguntasOrgano,
} from "@/hooks/use-preguntas-organo";

const DATOS = preguntas as unknown as PreguntasOrgano;
const DOCUMENTOS = {
  id_externo: "EXP-1",
  items: [
    {
      id: 11,
      tipo: "legal",
      filename: "PCAP.pdf",
      uri: "https://ejemplo.test/11",
      status: "extracted",
      created_at: "2027-01-01T00:00:00Z",
    },
    {
      id: 12,
      tipo: "additional",
      filename: "Nota.pdf",
      uri: "https://ejemplo.test/12",
      status: "extracted",
      created_at: "2027-01-06T00:00:00Z",
    },
  ],
};

function montar(cambios: Partial<PreguntasOrgano> = {}, status?: number) {
  const fetch = fetchPorRuta(
    [/\/preguntas/, status ? { detail: "Fallo" } : { ...DATOS, ...cambios }, status],
    [/\/documentos$/, DOCUMENTOS],
  );
  // Una escritura devuelve su pregunta con lo que se le pidió, no la lista.
  const leer = fetch.getMockImplementation()!;
  fetch.mockImplementation((input: string, init?: RequestInit) => {
    if (init?.method !== "POST" && init?.method !== "PATCH") return leer(input, init);
    const { texto, estado } = JSON.parse(String(init.body)) as CambiosPregunta;
    const clave = decodeURIComponent(/\/preguntas\/([^?]+)/.exec(input)?.[1] ?? "");
    const previa = DATOS.preguntas?.find((pregunta) => pregunta.clave === clave) ?? escrita;
    return Promise.resolve(jsonResponse({ ...previa, ...(texto ? { texto } : {}), ...(estado ? { estado } : {}) }));
  });
  renderConQuery(<PreguntasOrganoPanel pursuitId={7} licitacionId="EXP-1" />);
  return fetch;
}

/** La escritura que salió por `fetch`: método, ruta y cuerpo. */
async function escritura(fetch: ReturnType<typeof fetchPorRuta>, metodo: string) {
  let hallada: { url: string; cuerpo: unknown } | undefined;
  await waitFor(() => {
    const llamada = fetch.mock.calls.find(([, init]) => init?.method === metodo);
    expect(llamada).toBeDefined();
    hallada = { url: String(llamada![0]), cuerpo: JSON.parse(String(llamada![1].body)) };
  });
  return hallada!;
}

const filaDe = (texto: string) => screen.getByText(texto).closest("li")!;

beforeEach(() => {
  rol.puedeEscribir = true;
});
afterEach(() => {
  vi.unstubAllGlobals();
  copiar.mockClear();
  guardar.mockClear();
});

describe("PreguntasOrganoPanel", () => {
  it("enseña el plazo y las dos partes de lo que no cuadra", async () => {
    montar();
    expect(await screen.findByText(/Puedes preguntar hasta el/)).toBeInTheDocument();
    const propuestas = screen.getByRole("region", { name: "Lo que no cuadra en el pliego" });
    expect(within(propuestas).getByText("PCAP.pdf")).toBeInTheDocument();
    expect(within(propuestas).getByRole("button", { name: "página 9" })).toBeInTheDocument();
    expect(within(propuestas).getByText("Fecha límite: 25/01/2027")).toBeInTheDocument();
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
    const equipo = screen.getByRole("region", { name: "Preguntas del equipo" });
    expect(within(equipo).getByText("¿Cuál de las dos fechas es la válida?")).toBeInTheDocument();
    expect(within(equipo).getByText("¿Se puede visitar la sede?")).toBeInTheDocument();
    expect(
      fetch.mock.calls.filter(([url, init]) => /\/preguntas/.test(String(url)) && init?.method !== "POST"),
    ).toHaveLength(1);
  });

  it("anota una duda propia y vacía el campo", async () => {
    const fetch = montar();
    const campo = await screen.findByLabelText("Anotar una duda");
    expect(screen.getByRole("button", { name: "Anotar" })).toBeDisabled();
    fireEvent.change(campo, { target: { value: "¿Hay visita?" } });
    fireEvent.click(screen.getByRole("button", { name: "Anotar" }));
    expect((await escritura(fetch, "POST")).cuerpo).toEqual({ texto: "¿Hay visita?" });
    await waitFor(() => expect(campo).toHaveValue(""));
  });

  it("registra el envío con su fecha, que no puede ser futura", async () => {
    const fetch = montar();
    fireEvent.click(await screen.findByRole("button", { name: "Ya la he enviado" }));
    const dia = screen.getByLabelText("Enviada el");
    expect(dia).toHaveFocus();
    expect(screen.getByText(/Desde aquí no se envía nada/)).toBeInTheDocument();
    fireEvent.change(dia, { target: { value: diaISOEnDias(1) } });
    expect(screen.getByRole("button", { name: "Guardar envío" })).toBeDisabled();
    fireEvent.change(dia, { target: { value: diaISO() } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar envío" }));
    const { url, cuerpo } = await escritura(fetch, "PATCH");
    expect(url).toContain("/preguntas/m%3A1?");
    expect(cuerpo).toEqual({ estado: "enviada", enviada_el: diaISO() });
    // Guardado: el formulario se cierra.
    await waitFor(() => expect(screen.queryByLabelText("Enviada el")).not.toBeInTheDocument());
  });

  it("no guarda una respuesta vacía", async () => {
    const enviada = { ...DATOS.preguntas![1], enviada_el: diaISOEnDias(-2) } as PreguntaOrgano;
    const fetch = montar({ preguntas: [enviada] });
    fireEvent.click(await screen.findByRole("button", { name: "Registrar respuesta" }));
    const guardarRespuesta = screen.getByRole("button", { name: "Guardar respuesta" });
    expect(guardarRespuesta).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Qué ha contestado el órgano"), {
      target: { value: "120.000 €" },
    });
    fireEvent.change(screen.getByLabelText("Respondida el"), { target: { value: diaISOEnDias(-3) } });
    expect(screen.getByText("La respuesta no puede ser anterior al envío.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Respondida el"), { target: { value: diaISO() } });
    fireEvent.click(guardarRespuesta);
    expect((await escritura(fetch, "PATCH")).cuerpo).toEqual({
      estado: "respondida",
      respuesta: "120.000 €",
      respondida_el: diaISO(),
      documento_id: null,
    });
  });

  it("enlaza el documento en el que contestó el órgano", async () => {
    const respondida: PreguntaOrgano = {
      ...(DATOS.preguntas![1] as PreguntaOrgano),
      estado: "respondida",
      respondida_el: "2027-01-06",
      documento_id: 12,
    };
    montar({ preguntas: [respondida] });
    expect(await screen.findByRole("link", { name: /Nota\.pdf/ })).toHaveAttribute("href", "https://ejemplo.test/12");
  });

  it("guarda el texto editado de un borrador", async () => {
    const fetch = montar();
    await screen.findByText("¿Se puede visitar la sede?");
    const fila = within(filaDe("¿Se puede visitar la sede?"));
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
    fireEvent.click(within(filaDe("¿Se puede visitar la sede?")).getByRole("button", { name: "Descartar" }));
    const { url, cuerpo } = await escritura(fetch, "PATCH");
    expect(url).toContain("/preguntas/m%3A1?");
    expect(cuerpo).toEqual({ estado: "descartada" });
  });

  it("cancelar la edición no cambia el borrador, y una descartada se recupera", async () => {
    const fetch = montar();
    await screen.findByText("¿Se puede visitar la sede?");
    const fila = within(filaDe("¿Se puede visitar la sede?"));
    fireEvent.click(fila.getByRole("button", { name: "Editar" }));
    fireEvent.change(fila.getByLabelText("Pregunta"), { target: { value: "¿Cuándo es la visita?" } });
    fireEvent.click(fila.getByRole("button", { name: "Cancelar" }));
    expect(screen.getByText("¿Se puede visitar la sede?")).toBeInTheDocument();
    fireEvent.click(within(filaDe("Esta ya no interesa")).getByRole("button", { name: "Volver a borrador" }));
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
    expect(copiar).toHaveBeenCalledWith("¿Se puede visitar la sede?", "Borradores copiados");
    fireEvent.click(screen.getByRole("button", { name: "Descargar en texto" }));
    expect(guardar).toHaveBeenCalledWith("preguntas-al-organo.txt", expect.any(Blob));
    expect(screen.getByRole("link", { name: /Abrir el expediente publicado/ })).toHaveAttribute(
      "href",
      "https://contrataciondelestado.es/expediente/1",
    );
  });

  it("con permiso de lectura no ofrece escribir", async () => {
    rol.puedeEscribir = false;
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

  it("un plazo vencido se avisa, y uno relativo enseña el texto del pliego", async () => {
    montar({ plazo_vencido: true });
    expect(await screen.findByText(/El plazo para preguntar acabó el/)).toBeInTheDocument();
  });

  it("un plazo sin fecha concreta no inventa una", async () => {
    montar({ plazo: { fecha: null, texto: "Hasta seis días antes del fin del plazo.", cita: null } });
    expect(await screen.findByText(/sin una fecha concreta/)).toBeInTheDocument();
    expect(screen.getByText("«Hasta seis días antes del fin del plazo.»")).toBeInTheDocument();
  });

  it("una fecha calculada dice de qué sale", async () => {
    montar({
      plazo: {
        fecha: "2027-01-14",
        explicacion: "Calculada: 6 días naturales antes del fin del plazo de presentación (20/01/2027).",
        texto: "Hasta seis días naturales antes del fin del plazo.",
        cita: null,
      },
    });
    expect(await screen.findByText(/Puedes preguntar hasta el/)).toBeInTheDocument();
    expect(screen.getByText(/Calculada: 6 días naturales antes/)).toBeInTheDocument();
  });

  it("si la lista no carga lo dice y deja reintentar", async () => {
    montar({}, 500);
    expect(await screen.findByText("No se pudieron cargar las preguntas")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });
});

describe("textoDeBorradores", () => {
  it("numera si hay varios y no incluye los enviados", () => {
    const [borrador, enviada] = DATOS.preguntas as PreguntaOrgano[];
    expect(textoDeBorradores([enviada])).toBe("");
    expect(textoDeBorradores([borrador, enviada, { ...borrador, texto: "¿Otra?" }])).toBe(
      "1. ¿Se puede visitar la sede?\n\n2. ¿Otra?",
    );
  });
});
