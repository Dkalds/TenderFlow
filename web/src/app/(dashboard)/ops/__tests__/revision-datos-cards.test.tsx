/**
 * Colas de revisión del dato y auditoría de verdad (Ops › Datos): las dos colas
 * se deciden solas en el cierre y aquí se corrigen.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { jsonResponse } from "@/hooks/__tests__/fetch-call";
import { RevisionDuplicadosCard } from "../_components/calidad-datos/revision-duplicados-card";
import { RevisionOrganosCard } from "../_components/calidad-datos/revision-organos-card";
import { VerdadDominioCard } from "../_components/calidad-datos/verdad-dominio-card";
import { escrituras, montarOps, pedidas } from "./montar-ops";

const PAR = {
  licitacion_id: "ted:123-2026",
  canonical_id: "EXP-1",
  clave_match: "clave",
  confianza: 0.8,
  titulo: "Soporte SAP (TED)",
  fuente: "ted",
  organo: "Servicio de Salud",
  fecha_publicacion: "2026-09-01",
  importe: 100000,
  titulo_canonica: "Soporte SAP",
  fuente_canonica: "placsp",
  organo_canonica: "Servicio de Salud",
  fecha_publicacion_canonica: "2026-08-30",
  importe_canonica: 100000,
};

const GRAFIA = {
  id: 4,
  nombre_original: "Ayto. Villanueva",
  alias_normalizado: "ayto villanueva",
  candidato_organo_id: 9,
  candidato_nombre: "Ayuntamiento de Villanueva",
  score: 0.9,
};

const VERDAD = {
  medido_en: "2026-10-23T08:00:00+00:00",
  violaciones: ["UTE: 9% de las adjudicaciones parecen una UTE expandida"],
  secciones: [
    {
      clave: "ute",
      titulo: "Adjudicaciones con pinta de UTE contada varias veces",
      estado: "violacion",
      metricas: [{ etiqueta: "Filas afectadas", valor: 9, unidad: "%", limite: 0.02, supera: true }],
    },
    {
      clave: "fechas_iso",
      titulo: "Fechas de texto que no son ISO-8601",
      estado: "error",
      metricas: [],
      error: "statement timeout",
    },
  ],
};

const duplicados = (items: object[], total = items.length, pendientes?: number) =>
  montarOps(<RevisionDuplicadosCard pendientes={pendientes} />, (_url, metodo) =>
    metodo === "POST" ? { licitacion_id: PAR.licitacion_id, detalle: "Hecho" } : { total, items },
  );
const organos = (cambios: object = {}) =>
  montarOps(<RevisionOrganosCard />, (_url, metodo) =>
    metodo === "POST" ? { id: 4, detalle: "Hecho" } : { total: 1, items: [{ ...GRAFIA, ...cambios }] },
  );
const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const sinBoton = (name: string) => expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();

afterEach(() => vi.unstubAllGlobals());

describe("RevisionDuplicadosCard", () => {
  it("enseña las dos filas del par y lo confirma sólo tras pedir confirmación", async () => {
    const fetchMock = duplicados([PAR], 1, 1);

    expect(await screen.findByText("Soporte SAP (TED)")).toBeInTheDocument();
    expect(screen.getByText("Soporte SAP")).toBeInTheDocument();
    expect(screen.getByText("1 pendiente")).toBeInTheDocument();

    fireEvent.click(boton("Es el mismo: ted:123-2026"));
    expect(escrituras(fetchMock)).toEqual([]);
    // Armada una decisión, la otra no se ofrece.
    sinBoton("No es el mismo: ted:123-2026");

    fireEvent.click(boton(/Confirmar: es el mismo/));
    const ruta = "/api/v1/admin/revision/duplicados/ted%3A123-2026/resolver";
    await waitFor(() => expect(escrituras(fetchMock)[0]).toEqual(["POST", ruta, { aceptar: true }]));
  });

  it("de lo que decidió una regla dice el motivo y solo ofrece lo contrario", async () => {
    duplicados([
      { ...PAR, estado: "confirmed", regla: "importe+adjudicatario+fecha_limite" },
      { ...PAR, licitacion_id: "pscp:2", estado: "rejected", regla: "relanzamiento" },
      { ...PAR, licitacion_id: "pscp:3", estado: "rejected", regla: "regla_nueva" },
    ]);

    expect(await screen.findByText(/coinciden el importe, el adjudicatario y la fecha límite/)).toBeInTheDocument();
    sinBoton("Es el mismo: ted:123-2026");
    expect(boton("No es el mismo: ted:123-2026")).toBeInTheDocument();
    expect(screen.getByText(/se volvió a convocar después de cerrarse/)).toBeInTheDocument();
    expect(boton("Es el mismo: pscp:2")).toBeInTheDocument();
    // Una regla que la pantalla no conoce se enseña con su nombre.
    expect(screen.getByText(/regla_nueva/)).toBeInTheDocument();
  });

  it("si la cola es más larga que la página, lo dice y deja llegar al resto", async () => {
    // Todo decidido por la regla: sin pendientes sigue habiendo páginas que recorrer.
    const fetchMock = duplicados([PAR], 1360, 0);

    expect(await screen.findByText("Se enseñan 1–1 de 1360.")).toBeInTheDocument();
    expect(screen.getByText("0 pendientes")).toBeInTheDocument();
    expect(boton("Anteriores")).toBeDisabled();

    fireEvent.click(boton("Siguientes"));
    await waitFor(() => expect(pedidas(fetchMock).at(-1)).toContain("offset=50"));

    // Buscar vuelve a la primera página.
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "ted:9" } });
    await waitFor(() => {
      expect(pedidas(fetchMock).at(-1)).toContain("offset=0");
      expect(pedidas(fetchMock).at(-1)).toContain("q=ted");
    });
  });

  it("lo que espera a la fuente dice por qué y deja decidir las dos cosas", async () => {
    duplicados([{ ...PAR, estado: "pending", regla: "adjudicada_solo_la_duplicada" }]);

    expect(await screen.findByText(/todavía no tiene la adjudicación/)).toBeInTheDocument();
    expect(boton("Es el mismo: ted:123-2026")).toBeInTheDocument();
    expect(boton("No es el mismo: ted:123-2026")).toBeInTheDocument();
  });

  it("si la búsqueda no encuentra nada, no dice que la cola está vacía", async () => {
    const fetchMock = duplicados([PAR]);
    await screen.findByText("Soporte SAP (TED)");
    fetchMock.mockImplementation(async () => jsonResponse({ total: 0, items: [] }));

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "nada" } });

    expect(await screen.findByText("Ningún par coincide")).toBeInTheDocument();
    expect(screen.getByRole("searchbox")).toHaveValue("nada");
  });

  it("rechazar manda aceptar=false", async () => {
    const fetchMock = duplicados([PAR]);
    fireEvent.click(await screen.findByRole("button", { name: "No es el mismo: ted:123-2026" }));
    fireEvent.click(boton(/Confirmar: no es el mismo/));
    await waitFor(() => expect(escrituras(fetchMock)[0]?.[2]).toEqual({ aceptar: false }));
  });
});

describe("RevisionOrganosCard", () => {
  it("separa una grafía sólo tras confirmar, con POST a su revisión", async () => {
    const fetchMock = organos();

    expect(await screen.findByText("Ayuntamiento de Villanueva")).toBeInTheDocument();
    fireEvent.click(boton("Es otro órgano: Ayto. Villanueva"));
    expect(escrituras(fetchMock)).toEqual([]);

    fireEvent.click(boton(/Confirmar: es otro órgano/));
    const ruta = "/api/v1/admin/revision/organos/4/resolver";
    await waitFor(() => expect(escrituras(fetchMock)[0]).toEqual(["POST", ruta, { aceptar: false }]));
  });

  it("lo que juntó una regla dice por qué y se puede separar", async () => {
    organos({ estado: "accepted", regla: "id_plataforma" });
    expect(await screen.findByText(/comparten perfil del contratante/)).toBeInTheDocument();
    expect(boton("Es otro órgano: Ayto. Villanueva")).toBeInTheDocument();
    sinBoton("Es el mismo: Ayto. Villanueva");
  });

  it("sin candidato no ofrece juntarla con nadie", async () => {
    organos({ candidato_organo_id: null, candidato_nombre: null });
    expect(await screen.findByRole("button", { name: "Es otro órgano: Ayto. Villanueva" })).toBeInTheDocument();
    sinBoton("Es el mismo: Ayto. Villanueva");
  });
});

describe("VerdadDominioCard", () => {
  it("marca la sección fuera de rango y dice cuál no se pudo medir", async () => {
    montarOps(<VerdadDominioCard />, () => VERDAD);

    expect(
      await screen.findByRole("heading", { name: "Adjudicaciones con pinta de UTE contada varias veces" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Fuera de rango")).toBeInTheDocument();
    expect(screen.getByText("Sin medir")).toBeInTheDocument();
    // El error de la BD va plegado en el detalle técnico, no en el texto.
    expect(screen.getByText("No se pudo medir")).toBeInTheDocument();
    expect(screen.getByText("statement timeout")).toBeInTheDocument();
    expect(screen.getByText("1 aviso fuera de rango")).toBeInTheDocument();
  });
});

describe("sin nada que enseñar", () => {
  it.each([
    ["duplicados", RevisionDuplicadosCard],
    ["órganos", RevisionOrganosCard],
  ])("la cola de %s vacía lo dice", async (_cola, Tarjeta) => {
    montarOps(<Tarjeta />, () => ({ total: 0, items: [] }));
    expect(await screen.findByText("No hay nada pendiente")).toBeInTheDocument();
  });

  it.each([
    ["Sólo los administradores pueden revisar los duplicados.", RevisionDuplicadosCard],
    ["Sólo los administradores pueden ver la auditoría del dato.", VerdadDominioCard],
  ])("sin permisos de admin dice «%s» en vez de enseñar un error crudo", async (aviso, Tarjeta) => {
    montarOps(<Tarjeta />, () => jsonResponse({ detail: "Admin required." }, 403));
    expect(await screen.findByText(aviso)).toBeInTheDocument();
  });
});
