/**
 * «Resultados de tus reglas»: no confunde un fallo con un vacío (antes cada
 * regla que fallaba devolvía `[]` y, con todas caídas, la pantalla decía que
 * ninguna licitación coincidía), ordena por lo que vence antes y deja hacer algo
 * con cada resultado sin salir de la lista.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { ResultadoCombinado } from "../_hooks/watchlist-matches";
import type { ApiRule } from "../_hooks/watchlist-rule-types";

const { abrir, descartar, descargarBlob } = vi.hoisted(() => ({
  abrir: vi.fn(),
  descartar: vi.fn(),
  descargarBlob: vi.fn(),
}));
vi.mock("../_hooks/use-acciones-resultado", () => ({
  useAccionesResultado: () => ({ abrir, abriendo: false, descartar }),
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
  // Las de antes de 2026-12 guardaban el código de nombre.
  { id: 2, nombre: "CLOUD_INFRA", tecnologia: "CLOUD_INFRA", active: true },
] as ApiRule[];

function pintar(props: Partial<Parameters<typeof ResultadosCombinados>[0]>) {
  render(
    <TooltipProvider>
      <ResultadosCombinados combined={undefined} loading={false} {...props} />
    </TooltipProvider>,
  );
}

const titulos = () => screen.getAllByRole("link", { name: /^Expediente/ }).map((enlace) => enlace.textContent);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-02-01T10:00:00Z") });
  vi.clearAllMocks();
});
afterEach(() => {
  vi.useRealTimers();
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
    expect(screen.getByText("2 d para cierre")).toBeInTheDocument();
    expect(screen.getByText("Sin fecha límite")).toBeInTheDocument();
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
    expect(screen.getByText("2 abiertas · 1 nueva · 1 descartada")).toBeInTheDocument();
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

  it("enseña quince y despliega el resto", () => {
    pintar({ combined: Array.from({ length: 20 }, (_, i) => resultado(String(i))) });
    expect(screen.getAllByRole("listitem")).toHaveLength(15);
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
