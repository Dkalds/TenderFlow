import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { fetchPorRuta, renderConQuery } from "@/components/pliego/__tests__/pliego-render";
import { diaISO, diaISOEnDias } from "@/lib/utils";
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
import { textoDeBorradores, type PreguntaOrgano, type PreguntasOrgano } from "@/hooks/use-preguntas-organo";

const DATOS = preguntas as unknown as PreguntasOrgano;
const DOCUMENTOS = {
  id_externo: "EXP-1",
  items: [
    { id: 11, tipo: "legal", filename: "PCAP.pdf", uri: "https://ejemplo.test/11", status: "extracted", created_at: "2027-01-01T00:00:00Z" },
    { id: 12, tipo: "additional", filename: "Nota.pdf", uri: "https://ejemplo.test/12", status: "extracted", created_at: "2027-01-06T00:00:00Z" },
  ],
};

function montar(cambios: Partial<PreguntasOrgano> = {}, status?: number) {
  const fetch = fetchPorRuta(
    [/\/preguntas/, status ? { detail: "Fallo" } : { ...DATOS, ...cambios }, status],
    [/\/documentos$/, DOCUMENTOS],
  );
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

  it("añade y descarta una propuesta por su clave, sin mandar el texto", async () => {
    const fetch = montar();
    fireEvent.click(await screen.findByRole("button", { name: /^Añadir a las preguntas/ }));
    const { url, cuerpo } = await escritura(fetch, "POST");
    expect(url).toContain("/api/v1/pursuits/7/preguntas?organization_id=21");
    expect(cuerpo).toEqual({ propuesta: "p:fecha_limite:def", descartar: false });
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
    expect(await screen.findByRole("link", { name: /Nota\.pdf/ })).toHaveAttribute(
      "href",
      "https://ejemplo.test/12",
    );
  });

  it("edita y descarta un borrador, y recupera una descartada", async () => {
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

  it("dice lo que no se sabe: plazo sin dato, revisión fallida y sin preguntas", async () => {
    montar({ plazo: null, estado_ficha: "sin_ficha", revision_fallida: true, propuestas: [], preguntas: [] });
    expect(await screen.findByText(/Plazo para preguntar: sin dato/)).toHaveTextContent("aún no está extraída");
    expect(screen.getByText("No se ha podido revisar el pliego")).toBeInTheDocument();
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
