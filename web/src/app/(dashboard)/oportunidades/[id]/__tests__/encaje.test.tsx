/**
 * Encaje: lo que pide el pliego frente a la capacidad de la organización (CU-06).
 *
 * El motor y su golden están probados en Python; esto fija que la pantalla no
 * ablanda sus reglas: qué dice de una duda, de un «cumple» sin cita y de la
 * versión de ficha sobre la que habla.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { GoNoGoChecklist } from "@/hooks/use-pursuit-checklist";
import { conPantalla } from "@/test/pantalla";
import { respuesta } from "@/test/respuesta-api";

vi.mock("next/navigation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("next/navigation")>()),
  useParams: () => ({ id: "9" }),
}));
vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { DESCARGA, FICHA, LICITACION, montarFicha, TEST_LENTO } from "./montar-ficha";

type Familia = NonNullable<GoNoGoChecklist["familias"]>[number];
type Item = NonNullable<Familia["items"]>[number];

function familia(clave: Familia["familia"], etiqueta: string, ...items: Partial<Item>[]): Familia {
  const completos = items.map(
    (item) => ({ familia: clave, motivo: "Porque sí.", evidencia: [], fuente: "pliego", ...item }) as Item,
  );
  const { veredicto, fuente } = completos[0];
  return { familia: clave, etiqueta, veredicto, sin_hechos: false, fuente, items: completos };
}

const cita = (page_number: number, quote: string) => ({ documento_id: 11, page_number, quote, ocr: false });

const CERTIFICACIONES = familia("certifications", "Certificaciones", {
  requisito: "ISO 27001",
  veredicto: "cumple",
  motivo: "La organización declara «ISO 27001» (vigente hasta 2027-01-01).",
  evidencia: [cita(4, "certificado ISO 27001 en vigor")],
  dato_organizacion: "ISO 27001",
});
const ECONOMICA = familia("economic_solvency", "Solvencia económica", {
  requisito: "Volumen anual de negocio de 1.200.000 €",
  veredicto: "desconocido",
  motivo: "La organización no ha declarado su facturación anual.",
  evidencia: [cita(9, "volumen anual de negocio de 1.200.000 €")],
});
const TECNICA = familia("technical_solvency", "Solvencia técnica", {
  requisito: "Contratos similares por más de 800.000 €",
  veredicto: "no_cumple",
  motivo: "La mejor referencia declarada no llega al umbral de 800.000 €.",
  evidencia: [cita(10, "contratos similares por importe superior a 800.000 €")],
  dato_organizacion: "Ayuntamiento de Madrid (2025), 400.000 €",
});
// El caso defensivo: la API no emite `cumple` sin cita, y si algún día lo
// hiciera la pantalla no puede darlo por cumplido.
const EQUIPO = familia("team_requirements", "Equipo requerido", {
  requisito: "Jefe de proyecto",
  veredicto: "cumple",
  motivo: "La plantilla declarada cubre el perfil.",
  dato_organizacion: "Jefe de proyecto: 2 personas, 6 años",
});
const FAMILIAS = [CERTIFICACIONES, ECONOMICA, TECNICA, EQUIPO];

const contraste = (cambios: Partial<GoNoGoChecklist> = {}): Partial<GoNoGoChecklist> => ({
  ficha_estado: "extracted",
  extraction_version: "v3",
  ficha_actualizada: "2026-09-01T10:00:00Z",
  familias: FAMILIAS,
  total_requisitos: 4,
  requisitos_extraidos: 4,
  cumple: 2,
  no_cumple: 1,
  desconocido: 1,
  desconocido_extraidos: 1,
  ...cambios,
});
/** Lo que manda la API por cada familia de la que no se sacó nada. */
const sinHechos = ({ familia: clave, etiqueta }: Familia): Familia => ({
  ...familia(clave, etiqueta, { requisito: etiqueta, veredicto: "desconocido" }),
  sin_hechos: true,
});
const SIN_NADA = {
  familias: FAMILIAS.map(sinHechos),
  requisitos_extraidos: 0,
  cumple: 0,
  no_cumple: 0,
  desconocido_extraidos: 0,
};

const montar = (datos: unknown = contraste(), api: Record<string, unknown> = {}) =>
  montarFicha({
    url: "?tab=encaje",
    api: {
      [`GET ${FICHA}/checklist`]: datos,
      [`GET ${LICITACION}/documentos`]: { items: [{ id: 11, filename: "pliego-administrativo.pdf", tipo: "PCAP" }] },
      ...api,
    },
  });
const tabla = async () => within(await screen.findByRole("region", { name: "Lo que piden y lo que tienes" }, DESCARGA));
const elegido = () => within(screen.getByRole("region", { name: "Requisito elegido" }));
const COMPLETAR = { name: /Completar la capacidad de tu organización/ };

describe("Encaje", TEST_LENTO, () => {
  beforeEach(() => conPantalla(1440));

  it("empareja cada requisito con lo que tienes, por familias, y dice sobre qué ficha habla", async () => {
    montar();
    const lista = await tabla();
    for (const { etiqueta } of FAMILIAS) expect(lista.getByRole("region", { name: etiqueta })).toBeInTheDocument();
    expect(screen.getByText("Cumples 2 de 4.")).toBeInTheDocument();
    expect(screen.getByText("Uno no se cumple y queda 1 duda.")).toBeInTheDocument();
    const fila = lista.getByRole("button", { name: /Contratos similares/ });
    expect(fila).toHaveTextContent("No lo cumples:");
    expect(fila).toHaveTextContent("Ayuntamiento de Madrid (2025), 400.000 €");
    expect(lista.getByText(/la ficha del 1 sept? 2026 \(extractor v3\)\. Esto no decide el Go\/No-Go/)).toBeVisible();
  });

  it("abre de entrada lo que no se cumple, y elegir otro cambia el detalle", async () => {
    montar();
    const lista = await tabla();
    expect(elegido().getByText("La mejor referencia declarada no llega al umbral de 800.000 €.")).toBeInTheDocument();
    fireEvent.click(lista.getByRole("button", { name: /ISO 27001/ }));
    expect(elegido().getByText(/La organización declara «ISO 27001»/)).toBeInTheDocument();
    expect(lista.getByRole("button", { name: /ISO 27001/ })).toHaveAttribute("aria-pressed", "true");
    // También desde su puente, en el río.
    const rio = within(screen.getByRole("list", { name: "Requisitos sobre el río" }));
    fireEvent.click(rio.getByRole("button", { name: "Jefe de proyecto. Por comprobar" }));
    expect(elegido().getByRole("heading", { name: "Jefe de proyecto" })).toBeInTheDocument();
  });

  it("la cita abre la página del pliego que lo dice", async () => {
    montar();
    await tabla();
    fireEvent.click(
      await elegido().findByRole("button", { name: /pliego-administrativo\.pdf\s*, página\s*10/ }, DESCARGA),
    );
    expect(await screen.findByRole("dialog", {}, DESCARGA)).toHaveTextContent("pliego-administrativo.pdf");
  });

  it("una duda dice por qué y, si el hueco es nuestro, dónde se rellena", async () => {
    montar();
    fireEvent.click((await tabla()).getByRole("button", { name: /Volumen anual/ }));
    expect(elegido().getByText("La organización no ha declarado su facturación anual.")).toBeInTheDocument();
    expect(elegido().getByRole("link", COMPLETAR)).toHaveAttribute("href", "/equipo?tab=organizacion#capacidad");
  });

  it("un ENS declarado sin su categoría se enseña y se completa en la empresa, no se pregunta al órgano", async () => {
    const ens = familia("certifications", "Certificaciones", {
      requisito: "ENS categoría ALTA",
      veredicto: "desconocido",
      motivo: "La organización declara «ENS», y no consta que acredite ENS de categoría alta.",
      evidencia: [cita(4, "certificado ENS de categoría ALTA")],
      dato_organizacion: "ENS",
      falta_declarar: true,
    });
    montar(
      contraste({ familias: [ens, ECONOMICA, TECNICA, EQUIPO], cumple: 1, desconocido: 2, desconocido_extraidos: 2 }),
    );
    const fila = (await tabla()).getByRole("button", { name: /ENS categoría ALTA/ });
    expect(fila).toHaveTextContent("Por comprobar:");
    fireEvent.click(fila);
    expect(elegido().getByRole("link", COMPLETAR)).toBeInTheDocument();
    expect(elegido().queryByRole("button", { name: "Preguntar al órgano" })).toBeNull();
  });

  it("no da por cumplido un requisito que llega sin cita del pliego", async () => {
    montar();
    const fila = (await tabla()).getByRole("button", { name: /Jefe de proyecto/ });
    expect(fila).toHaveTextContent("Por comprobar:");
    fireEvent.click(fila);
    expect(elegido().getByText(/sin ninguna cita del pliego que lo respalde/)).toBeInTheDocument();
  });

  it.each([
    ["placsp", "PLACSP"],
    ["pscp", "PSCP"],
  ] as const)("lo que sale de la publicación oficial (%s) no necesita cita", async (fuente, nombre) => {
    const oficial = familia("economic_solvency", "Solvencia económica", {
      requisito: "Volumen anual de negocios",
      veredicto: "cumple",
      dato_organizacion: "1.200.000 € en 2025",
      fuente,
    });
    montar(
      contraste({
        ficha_estado: null,
        extraction_version: null,
        ficha_actualizada: null,
        condiciones_actualizadas: "2026-10-12T10:00:00Z",
        familias: [sinHechos(CERTIFICACIONES), oficial],
        requisitos_extraidos: 1,
        cumple: 1,
        no_cumple: 0,
        desconocido_extraidos: 0,
      }),
    );
    const lista = await tabla();
    expect(lista.getByRole("button", { name: /Volumen anual de negocios/ })).toHaveTextContent("Lo cumples:");
    expect(lista.getByText(`Publicación oficial (${nombre})`)).toBeInTheDocument();
    expect(lista.getByText(/Sin requisitos leídos en el pliego: certificaciones\./)).toBeInTheDocument();
    expect(lista.getByText(/la publicación oficial del 12 oct 2026/)).toBeInTheDocument();
    expect(elegido().getByText(new RegExp(`publicación oficial en ${nombre}`))).toBeInTheDocument();
  });

  it("un pliego leído sin requisitos no culpa al perfil", async () => {
    montar(contraste(SIN_NADA));
    expect(await screen.findByText("El pliego no trae requisitos que comparar", {}, DESCARGA)).toBeInTheDocument();
    expect(screen.queryByRole("link", COMPLETAR)).not.toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Requisitos sobre el río" })).not.toBeInTheDocument();
  });

  it("sin leer ofrece leerlo, y mientras se lee no lo vuelve a pedir", async () => {
    const sinFicha = contraste({ ...SIN_NADA, ficha_estado: null, extraction_version: null, ficha_actualizada: null });
    const { unmount } = montar(sinFicha);
    expect(await screen.findByText("Falta leer el pliego.", {}, DESCARGA)).toBeInTheDocument();
    expect((await screen.findAllByRole("button", { name: /Extraer pliego/ })).length).toBeGreaterThan(0);
    unmount();

    montar(sinFicha, { [`GET ${LICITACION}/ficha-pliego/estado`]: { running: true } });
    expect(await screen.findByText("Leyendo el pliego.", {}, DESCARGA)).toBeInTheDocument();
  });

  it("si el contraste falla lo dice y deja reintentar", async () => {
    const { servidor } = montar(respuesta(500, { detail: "caído" }));
    const aviso = await screen.findByText("No se pudo contrastar el pliego con tu capacidad", {}, DESCARGA);
    servidor.api[`GET ${FICHA}/checklist`] = contraste();
    fireEvent.click(within(aviso.closest("[role=alert]") as HTMLElement).getByRole("button", { name: /Reintentar/ }));
    expect(await tabla()).toBeTruthy();
  });

  it("con muchos requisitos el río rotula las familias, y la tabla los sigue nombrando todos", async () => {
    const muchos = Array.from({ length: 12 }, (_, i) => ({
      requisito: `Perfil ${i + 1}`,
      veredicto: "desconocido" as const,
    }));
    montar(contraste({ familias: [CERTIFICACIONES, familia("team_requirements", "Equipo requerido", ...muchos)] }));
    const lista = await tabla();
    expect(lista.getAllByRole("button")).toHaveLength(13);
    const rio = screen.getByRole("list", { name: "Requisitos sobre el río" });
    expect(rio).toHaveTextContent("Equipo requerido");
    expect(rio).not.toHaveTextContent("Perfil 1");
    expect(within(rio).getByRole("button", { name: "Perfil 12. Por comprobar" })).toBeInTheDocument();
  });

  it("en tableta el detalle se abre en su fila; en móvil, bajo su puente", async () => {
    conPantalla(900);
    const { unmount } = montar();
    const fila = (await tabla()).getByRole("button", { name: /Contratos similares/ });
    expect(fila).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(fila);
    expect((await tabla()).getByText(/no llega al umbral/)).toBeInTheDocument();
    unmount();

    conPantalla(390);
    montar();
    const rio = within(await screen.findByRole("list", { name: "Lo que piden y lo que tienes" }, DESCARGA));
    const puente = rio.getByRole("button", { name: /Contratos similares/ });
    fireEvent.click(puente);
    expect(rio.getByText(/no llega al umbral/)).toBeInTheDocument();
    fireEvent.click(puente);
    await waitFor(() => expect(rio.queryByText(/no llega al umbral/)).not.toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "Lo que piden y lo que tienes" })).not.toBeInTheDocument();
  });
});
