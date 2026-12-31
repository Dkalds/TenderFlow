/** Equipo › Empresa: a cuántos concursos se llega, qué se abre al marcar, y cómo se declara un papel (CU-30 y CU-52). */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import politicaApi from "@/test/fixtures/pursuit-adjuntos-politica.json";
import type { Organization } from "@/hooks/use-organization";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import { cuerpos, pedidas, respuesta, servir } from "@/test/respuesta-api";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: null }) }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { irA } from "@/test/navegacion-superficial";
import { EmpresaView } from "../empresa-view";

const API = "/api/v1/organizations/7";
const ACME: Organization = { id: 7, name: "Acme", role: "owner", is_personal: false, created_at: "2026-01-01" };

const concurso = (id_externo: string, estado: string, con: string[] = []) => ({
  id_externo,
  titulo: `Concurso ${id_externo}`,
  organo: `Órgano ${id_externo}`,
  importe: 100_000,
  fecha_limite: "2027-02-17",
  estado,
  faltan: con.length ? [{ requisito: "ENS media", motivo: "No está declarado.", con }] : [],
  por_comprobar: 0,
});
const ALCANCE = {
  organization_id: 7,
  declarada: true,
  total: 4,
  cumple: 1,
  sin_leer: 1,
  por_comprobar: 0,
  truncado: false,
  tecnologias: [
    {
      tecnologia: "SAP",
      cumple: 1,
      licitaciones: [
        concurso("A", "cumple"),
        concurso("B", "falta", ["cert:ens"]),
        concurso("C", "falta", ["cert:ens"]),
        concurso("D", "sin_leer"),
      ],
    },
  ],
  opciones: [{ id: "cert:ens", nombre: "ENS, categoría media", abre: 2, piden: 2 }],
  papeles: [
    { nombre: "ISO 9001", vigente_hasta: "2027-01-24", id_externo: "A", titulo: "Concurso A", organo: "Osakidetza" },
  ],
  documentos: [
    { plantilla: "deuc", nombre: "Documento europeo", faltan: ["Cargo de quien firma"] },
    { plantilla: "oferta", nombre: "Oferta económica", faltan: [] },
  ],
};
const ISO = { nombre: "ISO 9001", tipo: "certificacion_tecnica", ambito: "company", vigente_hasta: "2027-01-24" };
const CAPACIDAD = {
  organization_id: 7,
  certificaciones: [ISO],
  facturacion: [{ ejercicio: 2026, importe_eur: 1_200_000 }],
  referencias: [{ organo: "Osakidetza", anio: 2025, importe_eur: 410_000, tecnologia: "SAP", expediente_id: null }],
  perfiles_equipo: [],
  vigencias: [
    {
      nombre: "ISO 9001",
      tipo: ISO.tipo,
      categoria: "tecnica",
      vigente_hasta: ISO.vigente_hasta,
      estado: "caduca_pronto",
      dias_restantes: 24,
    },
  ],
};
const AJUSTES = {
  ...respuestaDeContrato("/api/v1/organizations/{organization_id}/settings"),
  tecnologias: ["SAP"],
  datos_licitador: { domicilio: "Calle Mayor, 1", email: "ofertas@acme.es", firmante_nombre: "Persona Firmante" },
};
const LECTURA = { tipo: "certificacion_tecnica", nombre: "ISO 14001", vigente_hasta: "2028-11-12", cita: null };

let api: Record<string, unknown>;
let fetchMock: ReturnType<typeof servir>;

function pintar(cambios: Partial<Organization> = {}) {
  const organizacion = { ...ACME, ...cambios };
  const canManage = organizacion.role === "owner" || organizacion.role === "admin";
  render(<EmpresaView organizacion={organizacion} canManage={canManage} onPersonas={vi.fn()} />, {
    wrapper: conProveedores(),
  });
}
const titular = () => screen.findByRole("heading", { name: /^Puedes presentarte/ });
const enviadas = () => pedidas(fetchMock).filter((peticion) => !peticion.startsWith("GET"));
const pdf = new File(["%PDF-1.4"], "iso14001.pdf", { type: "application/pdf" });
const soltar = async (fichero = pdf) =>
  fireEvent.change(await screen.findByLabelText("PDF del papel"), { target: { files: [fichero] } });

beforeEach(() => {
  irA("/equipo?tab=organizacion");
  api = {
    [`GET ${API}/alcance`]: ALCANCE,
    [`GET ${API}/capabilities`]: CAPACIDAD,
    [`PUT ${API}/capabilities`]: CAPACIDAD,
    [`GET ${API}/settings`]: AJUSTES,
    [`PUT ${API}/settings`]: AJUSTES,
    [`GET ${API}/nifs`]: {
      organization_id: 7,
      nifs: [{ nif: "B12345674", razon_social: "Acme, S. L.", principal: true }],
    },
    [`GET ${API}/documentos`]: [],
    [`POST ${API}/documentos`]: respuesta(201, {}),
    [`POST ${API}/documentos/lectura`]: LECTURA,
    "GET /api/v1/pursuits/adjuntos/politica": { ...politicaApi, almacen_disponible: true },
    "GET /api/v1/pursuits": { items: [], total: 3 },
    "GET /api/v1/organizations": [ACME],
  };
  fetchMock = servir((url, metodo) => {
    const peticion = `${metodo} ${url.split("?")[0]}`;
    if (!(peticion in api)) throw new Error(`petición inesperada: ${peticion}`);
    return api[peticion];
  });
});
afterEach(() => irA("/equipo"));

describe("a cuántos concursos llegas", () => {
  it("dice los de hoy y los de la mejor opción, y al marcarla enciende sus ventanas", async () => {
    pintar();
    expect(await titular()).toHaveTextContent("Puedes presentarte a 1 de 4. Con ENS, categoría media, a 3.");
    expect(screen.getByRole("button", { name: "SAP 1 de 4" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: "ENS, categoría media: abre 2 más" }));
    expect(await titular()).toHaveTextContent("Así llegarías a 3.");
    expect(screen.getByRole("button", { name: "SAP 3 de 4" })).toBeInTheDocument();
  });

  it("lista los concursos de una tecnología con lo que falta en cada uno", async () => {
    pintar();
    fireEvent.click(await screen.findByRole("button", { name: "SAP 1 de 4" }));
    fireEvent.click(screen.getByRole("button", { name: "Ver los 4 concursos" }));
    const lista = within(screen.getByRole("list", { name: "Concursos de SAP" }));
    const filas = lista.getAllByRole("button");
    expect(filas.map((fila) => fila.lastChild?.textContent)).toEqual([
      "Puedes presentarte",
      "Te falta algo",
      "Te falta algo",
      "Sin requisitos leídos",
    ]);
    fireEvent.click(filas[1]);
    expect(filas[1]).toHaveAttribute("aria-expanded", "true");
    expect(lista.getByText("Te falta: ENS media.")).toBeInTheDocument();
    expect(lista.getByText("No está declarado.")).toBeInTheDocument();
    expect(lista.getByRole("link", { name: "Abrir la ficha" })).toHaveAttribute("href", expect.stringContaining("B"));
  });

  it("sin nada declarado un edificio dice cuántos concursos tiene, no que no se llega a ninguno", async () => {
    api[`GET ${API}/alcance`] = { ...ALCANCE, declarada: false, cumple: 0 };
    pintar();
    expect(await screen.findByRole("button", { name: "SAP 4 concursos" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /^Hay 4 concursos abiertos de lo tuyo\./ })).toBeInTheDocument();
  });

  it("la leyenda nombra solo lo que hay a la vista", async () => {
    pintar();
    await titular();
    expect(screen.getByText("Puedes presentarte")).toBeInTheDocument();
    expect(screen.queryByText("Por comprobar")).not.toBeInTheDocument();
    expect(screen.queryByText("Se encendería")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "ENS, categoría media: abre 2 más" }));
    expect(screen.getByText("Se encendería")).toBeInTheDocument();
  });

  it("la cifra que se propone es la que cubre esos concursos, no la que pide cada uno", async () => {
    const facturacion = {
      id: "facturacion",
      nombre: "2 M € de facturación en un año",
      abre: 0,
      piden: 2,
      importe: 2e6,
    };
    api[`GET ${API}/alcance`] = { ...ALCANCE, opciones: [facturacion] };
    pintar();
    expect(await screen.findByText(/^Con 2\sM\s€ cubrirías 2 concursos$/)).toBeInTheDocument();
  });

  it("si no se puede calcular lo dice y deja reintentar, con el resto de la página en pie", async () => {
    api[`GET ${API}/alcance`] = respuesta(500, { detail: "fallo" });
    pintar();
    expect(await screen.findByText("No se pudo calcular a qué concursos llegas")).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Un papel caduca pronto" })).toBeInTheDocument();
  });
});

describe("los papeles", () => {
  it("lee el PDF, pregunta, y al decir que sí declara el papel y guarda el documento", async () => {
    pintar();
    expect(await screen.findByText(/Caduca antes de que cierre Osakidetza/)).toBeInTheDocument();
    await soltar();
    expect(await screen.findByText(/^ISO 14001, hasta el 12 nov 2028\. ¿Está bien\?$/)).toBeInTheDocument();
    // Leer no guarda nada.
    expect(enviadas()).toEqual([`POST ${API}/documentos/lectura`]);

    fireEvent.click(screen.getByRole("button", { name: "Sí, guardar" }));
    expect(await screen.findByText(/^ISO 14001: guardado\./)).toBeInTheDocument();
    expect(cuerpos(fetchMock, "PUT")[0]).toMatchObject({
      certificaciones: [ISO, { nombre: "ISO 14001", vigente_hasta: "2028-11-12" }],
      facturacion: CAPACIDAD.facturacion,
    });
    await waitFor(() =>
      expect(enviadas()).toContain(`POST ${API}/documentos?tipo=certificado&vigente_hasta=2028-11-12`),
    );
  });

  it.each([
    ["se han encendido 2 ventanas más", ALCANCE, { ...ALCANCE, cumple: 3 }],
    // Sin saber a cuántos se llegaba, todas parecerían nuevas.
    ["Te avisaremos 60, 30 y 7 días antes", respuesta(500, { detail: "fallo" }), { ...ALCANCE, cumple: 3 }],
  ])("al guardarlo dice lo que ha cambiado: «%s»", async (dice, antes, despues) => {
    api[`GET ${API}/alcance`] = antes;
    pintar();
    await soltar();
    const guardar = await screen.findByRole("button", { name: "Sí, guardar" });
    await waitFor(() => expect(pedidas(fetchMock, "/alcance")).not.toHaveLength(0));
    api[`GET ${API}/alcance`] = despues;
    fireEvent.click(guardar);
    expect(await screen.findByRole("heading", { name: /^Puedes presentarte a 3 de 4\./ })).toBeInTheDocument();
    expect(await screen.findByText(/^ISO 14001: guardado\./)).toHaveTextContent(dice);
  });

  it("si el PDF no se entiende deja escribirlo a mano, y sin nombre no guarda", async () => {
    api[`POST ${API}/documentos/lectura`] = { tipo: null, nombre: null, vigente_hasta: null, cita: null };
    pintar();
    await soltar();
    const formulario = within(await screen.findByRole("form", { name: "Lo que hemos leído" }));
    expect(formulario.getByRole("button", { name: "Guardar" })).toBeDisabled();
    fireEvent.change(formulario.getByLabelText("Nombre"), { target: { value: "ISO 20000" } });
    fireEvent.click(formulario.getByRole("button", { name: "Guardar" }));
    await waitFor(() => expect(cuerpos(fetchMock, "PUT")[0]).toHaveProperty("certificaciones.1.nombre", "ISO 20000"));
  });

  it("un fichero que no es un PDF no se manda", async () => {
    pintar();
    await soltar(new File(["hola"], "foto.png", { type: "image/png" }));
    expect(await screen.findByText(/PDF/, { selector: "p.text-destructive" })).toBeInTheDocument();
    expect(enviadas()).toHaveLength(0);
  });
});

it("el dato que falta en la tarjeta se escribe ahí mismo, sin tocar los demás", async () => {
  pintar();
  expect(await screen.findByRole("heading", { name: "A tu tarjeta le falta un dato" })).toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText("Cargo de quien firma"), { target: { value: " Gerencia " } });
  fireEvent.click(screen.getByRole("button", { name: "Guardar cargo de quien firma" }));
  await waitFor(() =>
    expect(cuerpos(fetchMock, "PUT")).toEqual([
      { datos_licitador: { ...AJUSTES.datos_licitador, firmante_cargo: "Gerencia" } },
    ]),
  );
});

describe("las hojas", () => {
  it("un enlace con su fragmento abre la suya, y cerrarla lo quita sin salir de la página", async () => {
    irA("/equipo?tab=organizacion#facturacion");
    pintar();
    const hoja = await screen.findByRole("dialog", { name: "Lo que facturas" });
    expect(await within(hoja).findByLabelText("Importe (€)")).toHaveValue("1200000");
    fireEvent.click(within(hoja).getByRole("button", { name: /cerrar/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(window.location.href).toMatch(/\/equipo\?tab=organizacion$/);
  });

  it("cada «Cambiar» abre su tema", async () => {
    pintar();
    fireEvent.click(await screen.findByRole("button", { name: "Cambiar los contratos" }));
    expect(await screen.findByRole("dialog", { name: "Los contratos que puedes enseñar" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#contratos");
  });
});

// CU-34
describe("buscar la primera licitación", () => {
  const BUSQUEDA = { name: "Encuentra licitaciones para tu empresa" };

  it.each([
    ["en la de equipo, encima de lo que rellena", false],
    ["en la personal, debajo del alta", true],
  ])("sin oportunidades está %s, y el primer paso del Resumen llega a ella", async (_caso, is_personal) => {
    api["GET /api/v1/pursuits"] = { items: [], total: 0 };
    pintar({ is_personal });
    const busqueda = await screen.findByRole("group", BUSQUEDA);
    expect(await within(busqueda).findByLabelText("Nombre o NIF de tu empresa")).toBeInTheDocument();
    expect(busqueda).toHaveAttribute("id", "encuentra-licitaciones");
    expect(busqueda).toHaveAttribute("tabindex", "-1");
    if (is_personal) return;
    const papeles = document.getElementById("capacidad")!;
    expect(papeles.compareDocumentPosition(busqueda)).toBe(Node.DOCUMENT_POSITION_PRECEDING);
  });

  it.each([
    ["ya hay alguna", { items: [], total: 1 }],
    ["no se pueden comprobar", respuesta(500, { detail: "fallo" })],
  ])("no se ofrece si las oportunidades %s", async (_caso, oportunidades) => {
    api["GET /api/v1/pursuits"] = oportunidades;
    pintar();
    await waitFor(() => expect(pedidas(fetchMock, "/api/v1/pursuits?")).toHaveLength(1));
    await titular();
    expect(screen.queryByRole("group", BUSQUEDA)).not.toBeInTheDocument();
  });
});

it("quien no administra lo ve todo y no puede cambiar nada", async () => {
  irA("/equipo?tab=organizacion#contratos");
  pintar({ role: "member" });
  expect(await titular()).toHaveTextContent("Puedes presentarte a 1 de 4.");
  expect(await screen.findByText("Sin poner")).toBeInTheDocument();
  expect(await screen.findByText("ISO 9001")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: /Cambiar|Renovar|Subir|Suelta|Otra tecnología/ }),
  ).not.toBeInTheDocument();
  // Los NIF le darían un 403.
  expect(fetchMock.mock.calls.some(([entrada]) => String(entrada).includes("/nifs"))).toBe(false);
});
