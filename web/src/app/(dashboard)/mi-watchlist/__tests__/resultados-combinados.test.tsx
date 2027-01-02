import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { ResultadoCombinado } from "../_hooks/watchlist-matches";
import type { ApiRule } from "../_hooks/watchlist-rule-types";

const { abrir, descartar, descargarBlob, rol } = vi.hoisted(() => ({
  abrir: vi.fn(),
  descartar: vi.fn(),
  descargarBlob: vi.fn(),
  rol: { puede: true },
}));
vi.mock("../_hooks/use-acciones-resultado", () => ({
  useAccionesResultado: () => ({ puede: rol.puede, abrir, abriendo: false, descartar }),
}));
// El control «Seguir» tiene sus tests; aquí importa que la fila lo lleva.
vi.mock("@/components/seguir-boton", () => ({
  SeguirBoton: ({ nombreAccesible }: { nombreAccesible: { seguir: string } }) => (
    <button type="button">{nombreAccesible.seguir}</button>
  ),
}));
vi.mock("@/lib/export", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/export")>()),
  descargarBlob,
}));

import { ResultadosCombinados } from "../_components/resultados-combinados";

function resultado(id: string, over: Partial<ResultadoCombinado> = {}): ResultadoCombinado {
  return {
    id_externo: id,
    titulo: `Expediente ${id}`,
    ccaa: null,
    cpv: null,
    estado: "PUB",
    fecha_publicacion: "2026-01-02",
    primera_extraccion: "2026-01-02T09:00:00Z",
    fecha_limite: null,
    importe: 1000,
    organo_contratacion: "Ayuntamiento",
    url: null,
    reglas: [1],
    ...over,
  };
}

const REGLAS = [
  { id: 1, nombre: "SAP en Madrid", active: true },
  { id: 2, nombre: "CLOUD_INFRA", tecnologia: "CLOUD_INFRA", active: true },
] as ApiRule[];

function pintar(props: Partial<Parameters<typeof ResultadosCombinados>[0]>) {
  render(<ResultadosCombinados combined={undefined} loading={false} {...props} />, { wrapper: TooltipProvider });
}

const titulos = () => screen.getAllByRole("link", { name: /^Expediente/ }).map((enlace) => enlace.textContent);

beforeEach(() => {
  rol.puede = true;
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-02-01T10:00:00Z") });
});

describe("ResultadosCombinados", () => {
  it("con todas las reglas caídas enseña el error, no el vacío", () => {
    pintar({ error: new Error("500") });
    expect(screen.getByText("No se pudieron cargar los resultados de tus reglas")).toBeInTheDocument();
    expect(screen.queryByText(/Ninguna licitación abierta coincide/)).not.toBeInTheDocument();
  });

  it("con alguna regla caída avisa de que la lista es parcial", () => {
    pintar({ combined: [], sinRespuesta: 2 });
    expect(screen.getByText(/2 de tus reglas no respondieron/)).toBeInTheDocument();
    // Vacía y a medias no es un cero: no se sabe qué traen las que faltan.
    expect(screen.getByRole("heading", { name: "Resultados de tus reglas" })).toBeInTheDocument();
    expect(screen.queryByText(/Ninguna licitación abierta coincide/)).toBeNull();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });

  it("recortada no dice que esas sean todas", () => {
    pintar({ combined: [resultado("A"), resultado("B")], recortada: true });
    expect(screen.getByRole("heading", { name: "Las 2 más recientes de tus reglas" })).toBeInTheDocument();
  });

  it("una regla a solas y vacía habla de ella, no de las demás", () => {
    pintar({ combined: [], soloDe: "Nube" });
    expect(screen.getByRole("heading", { name: "Nube: 0 abiertas" })).toBeInTheDocument();
    expect(screen.getByText("Esta regla no trae ninguna licitación abierta")).toBeInTheDocument();
  });

  it("si ya se descartó todo lo dice, en vez de pedir que se aflojen las reglas", () => {
    pintar({ combined: [], descartadas: 3 });
    expect(screen.getByText("No queda nada por revisar")).toBeInTheDocument();
    expect(screen.queryByText(/Ninguna licitación abierta coincide/)).not.toBeInTheDocument();
  });

  it("ordena por plazo y deja al final lo que no publica fecha límite; o por publicación", () => {
    pintar({
      combined: [
        resultado("sin-fecha", { fecha_publicacion: "2026-01-31" }),
        resultado("lejos", { fecha_limite: "2026-03-01" }),
        resultado("cerca", { fecha_limite: "2026-02-03T14:00:00+01:00", fecha_publicacion: "2026-01-10" }),
      ],
    });
    expect(titulos()).toEqual(["Expediente cerca", "Expediente lejos", "Expediente sin-fecha"]);
    const [cerca, , sinFecha] = screen.getAllByRole("listitem");
    expect(cerca).toHaveTextContent("3feb");
    expect(sinFecha).toHaveTextContent("Sin fecha límite");
    expect(screen.getByRole("link", { name: "Revisarlas en el Radar" })).toHaveAttribute("href", "/radar?alertas=1");

    fireEvent.click(screen.getByRole("button", { name: "Más recientes" }));
    expect(titulos()).toEqual(["Expediente sin-fecha", "Expediente cerca", "Expediente lejos"]);
  });

  it("marca lo publicado esta semana y nombra las reglas que lo trajeron", () => {
    pintar({
      reglas: REGLAS,
      descartadas: 1,
      combined: [
        resultado("nueva", { fecha_publicacion: "2026-01-30", reglas: [1, 2] }),
        resultado("vieja", { fecha_publicacion: "2026-01-20" }),
      ],
    });
    const [nueva, vieja] = screen.getAllByRole("listitem");
    expect(within(nueva).getByText("Nueva")).toBeInTheDocument();
    // En su propia línea: detrás del órgano, el recorte se la podía comer.
    expect(within(nueva).getByText("Reglas: SAP en Madrid, Infraestructura, cloud y redes")).toBeInTheDocument();
    expect(within(vieja).queryByText("Nueva")).toBeNull();
    expect(screen.getByRole("heading", { name: "2 abiertas en tus reglas" })).toBeInTheDocument();
    expect(screen.getByText("1 nueva · 1 descartada o pospuesta")).toBeInTheDocument();
  });

  it("lo que llega tarde también es nuevo, y dice cuándo llegó", () => {
    pintar({
      combined: [resultado("tarde", { primera_extraccion: "2026-01-31T09:00:00Z" }), resultado("vieja")],
    });
    const [tarde, vieja] = screen.getAllByRole("listitem");
    expect(within(tarde).getByText("Nueva")).toBeInTheDocument();
    expect(tarde).toHaveTextContent(/Llegada a Outvey .*· Publicada/);
    expect(vieja).not.toHaveTextContent("Llegada a Outvey");
  });

  it("con una regla a solas lleva su nombre, y no lo repite en cada fila", () => {
    pintar({ reglas: REGLAS, soloDe: "SAP en Madrid", combined: [resultado("a")] });
    expect(screen.getByRole("heading", { name: "SAP en Madrid: 1 abierta" })).toBeInTheDocument();
    expect(screen.queryByText(/^Regla:/)).toBeNull();
  });

  it("lo que ya es oportunidad lleva a ella, en vez de abrirla otra vez", () => {
    pintar({ combined: [resultado("a")], enJuego: new Map([["a", 7]]) });
    expect(screen.getByRole("link", { name: "En juego: Expediente a" })).toHaveAttribute("href", "/oportunidades/7");
    expect(screen.queryByRole("button", { name: /Abrir oportunidad/ })).toBeNull();
  });

  it("el motivo solo sale cuando dice algo de la fila: la banda, no los criterios de la regla", () => {
    pintar({
      reglas: [REGLAS[0], { id: 2, nombre: "Calientes", active: true, banda_min: "Caliente" } as ApiRule],
      combined: [
        resultado("a", { motivo: "Comunidad: Madrid" }),
        resultado("b", { reglas: [2], motivo: "Caliente · Banda mínima del Radar: Caliente" }),
        // La trajeron las dos, y el motivo que queda es el de la primera.
        resultado("c", { reglas: [1, 2], motivo: "Comunidad: Madrid" }),
      ],
    });
    expect(screen.queryByText("Comunidad: Madrid")).toBeNull();
    expect(screen.getByText(/^Caliente ·/)).toBeInTheDocument();
  });

  it("solo dice el estado cuando se sale de «Publicada», y nunca su código", () => {
    pintar({ combined: [resultado("a"), resultado("b", { estado: "PRE" })] });
    expect(screen.getByText("Anuncio previo")).toBeInTheDocument();
    expect(screen.queryByText("Publicada")).toBeNull();
    expect(screen.queryByText("PUB")).toBeNull();
  });

  it("cada fila se guarda, se descarta o se abre como oportunidad", () => {
    const fila = resultado("a");
    pintar({ combined: [fila] });
    expect(screen.getByRole("button", { name: "Guardar en favoritos: Expediente a" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Descartar: Expediente a" }));
    expect(descartar).toHaveBeenCalledWith(fila);
    fireEvent.click(screen.getByRole("button", { name: "Abrir oportunidad: Expediente a" }));
    expect(abrir).toHaveBeenCalledWith(fila);
  });

  it("con el rol de solo lectura no se descarta ni se abre, y lo que ya está en juego se ve", () => {
    rol.puede = false;
    pintar({ combined: [resultado("a"), resultado("b")], enJuego: new Map([["a", 7]]) });
    expect(screen.queryByRole("button", { name: /^(Descartar|Abrir oportunidad)/ })).toBeNull();
    expect(screen.getByRole("link", { name: "En juego: Expediente a" })).toBeInTheDocument();
  });

  it("enseña ocho y despliega el resto", () => {
    pintar({ combined: Array.from({ length: 20 }, (_, i) => resultado(String(i))) });
    expect(screen.getAllByRole("listitem")).toHaveLength(8);
    fireEvent.click(screen.getByRole("button", { name: "Ver las 20" }));
    expect(screen.getAllByRole("listitem")).toHaveLength(20);
  });

  it("exporta lo que se ve, con la regla y el estado legibles", async () => {
    pintar({ reglas: REGLAS, combined: [resultado("a", { fecha_limite: "2026-02-10", reglas: [2] })] });
    fireEvent.click(screen.getByRole("button", { name: "Exportar CSV" }));
    const [nombre, blob, recurso] = descargarBlob.mock.calls[0] as [string, Blob, string];
    expect([nombre, recurso]).toEqual(["resultados-reglas.csv", "resultados-reglas"]);
    const csv = await blob.text();
    expect(csv).toContain("Fecha límite");
    expect(csv).toContain("Publicada");
    expect(csv).toContain("Infraestructura, cloud y redes");
  });
});
