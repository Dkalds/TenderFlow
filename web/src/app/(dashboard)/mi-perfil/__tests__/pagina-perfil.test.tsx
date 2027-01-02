/**
 * Mi perfil (CU-17): la primera vez, «Qué busco» y lo que rodea al formulario.
 * Un solo guardar para todo, nada que se borre a un clic ni se pierda sin
 * avisar, y el efecto a la vista antes de guardarlo.
 *
 * `primeraVez` se deja real (solo se dobla `registrarEvento`): lo que separa
 * activación de reajuste es su sello en `localStorage`.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { createEvent, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("@/lib/toast", () => ({ toast: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() } }));
vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento: vi.fn(),
}));
vi.mock("@/lib/auth", () => ({ useSession: () => ({ user: { user_id: "1" } }) }));
vi.mock("@/hooks/use-organization", () => ({
  organizacionResuelta: (id: unknown) => id !== undefined,
  useActiveOrganizationId: () => 7,
  useOrganizationMembers: () => ({ data: [] }),
  useOrganizations: () => ({ data: [{ id: 7, name: "Equipo", role: "member" }] }),
}));

import { registrarEvento } from "@/lib/analytics";
import type { Schemas } from "@/lib/api-types";
import { respuestaDeContrato } from "@/test/contrato";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { apiDoble } from "@/test/respuesta-api";
import { RETRASO_VISTA_PREVIA_MS } from "../_hooks/use-vista-previa";
import MiPerfilPage from "../page";
import { perfilEnServidor } from "./perfil-en-servidor";

const PERFIL = "/api/v1/me/profile";
const PREVIA_RUTA = `POST ${PERFIL}/preview`;
const PESOS_RUTA = "/api/v1/pursuits/weights-proposal";

const PERFIL_PROPIO = {
  weights: { importe: 25, plazo: 10, competencia: 20, margen: 20, afinidad: 15, senal_tecnica: 10 },
  afinidad_keywords: ["sap", "servicios"],
  excluidas: ["licencias"],
  cpvs: ["72000000"],
  ccaa: [],
  importe_min: null,
  importe_max: 5_000_000,
  visibility: "private",
  inherited: false,
  updated_at: "2026-09-06T16:57:21+00:00",
};

const PREVIA: Schemas["ScoringPreview"] = {
  afinidad_origen: "perfil",
  total_scored: 583,
  para_ti: 127,
  sin_comunidad: 3,
  bandas: { descarte: 0, tibia: 80, atractiva: 40, caliente: 7 },
  palabras: [
    { termino: "sap", abiertas: 12, solo: 4, con_alerta: true },
    { termino: "servicios", abiertas: 90, solo: 71, con_alerta: false },
  ],
  cpvs: [{ codigo: "72000000", nombre: "Servicios TI", abiertas: 30 }],
  excluidas: [{ termino: "licencias", licitaciones: 5 }],
  comunidades: [{ ccaa: "Galicia", para_ti: 9 }],
  chequeo: [
    { codigo: "palabra_amplia", termino: "servicios", cuenta: 71 },
    {
      codigo: "importe_max_corto",
      termino: "sap",
      cuenta: 2,
      subir_a: 15_000_000,
      ejemplos: [{ organo_contratacion: "ENAIRE", importe: 12_000_000 }],
    },
  ],
  sugerencias: { anadir: [{ termino: "nómina", licitaciones: 8 }], apartar: [] },
  puntos: [
    { id_externo: "L1", encaje: "para_ti", importe: 250_000, score: 82 },
    { id_externo: "L2", encaje: "zona", importe: null, score: 40 },
  ],
  primeras: [
    {
      id_externo: "L1",
      titulo: "Mantenimiento de SAP S/4HANA",
      organo_contratacion: "Ayuntamiento de Vigo",
      importe: 250_000,
      fecha_limite: "2099-11-20",
      score: 82,
      band: "Caliente",
      posicion_actual: 3,
    },
  ],
};

const ENCAJE: Schemas["EncajeLicitacion"] = {
  id_externo: "L9",
  titulo: "Plataforma de nómina",
  organo_contratacion: "ENAIRE",
  importe: 12_000_000,
  fecha_limite: "2099-01-20",
  score: 71,
  band: "Atractiva",
  encaje: "importe_max",
  palabras: ["sap"],
  cpvs: [],
  ccaa: "Galicia",
  excluida: null,
  fuera: null,
  arreglo: { campo: "importe_max", valor: 15_000_000 },
  desglose: { importe: 20, plazo: 8 },
  pesos: { importe: 25, plazo: 10 },
};

const PROPUESTA: Schemas["PropuestaDePerfil"] = {
  empresa: "Consultora Norte",
  nif: "B12345674", // pragma: allowlist secret
  contratos: 38,
  organismos: 12,
  importe_adjudicado: 9_400_000,
  desde: 2019,
  tecnologias: [{ tecnologia: "SAP", contratos: 21 }],
  palabras: [
    { termino: "sap", contratos: 21, marcada: true },
    { termino: "formación", contratos: 3, marcada: false },
  ],
  cpvs: [{ codigo: "72267100", nombre: "Mantenimiento de software", contratos: 14, marcada: true }],
  comunidades: [{ ccaa: "Galicia", contratos: 30, marcada: true }],
  importe_min: 50_000,
  importe_max: 2_000_000,
  es_pyme: true,
  referencias: [],
  certificaciones: [],
  domicilio: null,
};

let api: ReturnType<typeof apiDoble>;

const montar = () => render(<MiPerfilPage />, { wrapper: conProveedores() });
const boton = (name: string | RegExp) => screen.getByRole("button", { name });
const guardar = () => screen.queryByRole("button", { name: "Guardar" });
const cargado = () => screen.findByText("127 son para ti.", { exact: false }, { timeout: 3000 });
const guardados = () => api.llamadas(`PUT ${PERFIL}`).map(({ cuerpo }) => cuerpo);
const ensuciar = () => fireEvent.click(boton("Quitar servicios"));

beforeEach(() => {
  irA("/mi-perfil");
  window.localStorage.clear();
  Element.prototype.scrollTo ??= () => {};
  api = apiDoble({
    ...perfilEnServidor(PERFIL_PROPIO),
    [`DELETE ${PERFIL}`]: [204],
    [PREVIA_RUTA]: [200, PREVIA],
    [`POST ${PERFIL}/encaje`]: [200, ENCAJE],
    [`GET ${PERFIL}/propuesta`]: [200, PROPUESTA],
    [`GET ${PESOS_RUTA}`]: [200, respuestaDeContrato(PESOS_RUTA)],
    "GET /api/v1/organizations/7/settings": [200, { organization_id: 7, tecnologias: ["SAP", "ORACLE"] }],
    "GET /api/v1/meta/filters": [200, { cpv_nombres: [{ codigo: "48000000", nombre: "Paquetes de software" }] }],
  });
});

describe("qué hay en la página", () => {
  it("dice cuántas son para ti, qué trae cada palabra y las primeras del Radar", async () => {
    montar();
    expect(await cargado()).toBeInTheDocument();
    expect(await screen.findByText("De 583 por revisar en el ámbito de tu equipo.")).toBeInTheDocument();

    const tuyas = within(screen.getByRole("list", { name: "Tus palabras y tus CPV" }));
    expect(tuyas.getByText("sap").closest("li")).toHaveTextContent("12");
    expect(tuyas.getByRole("img", { name: "Con aviso" })).toBeInTheDocument();
    expect(tuyas.getByText("Servicios TI (CPV 72000000)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Ayuntamiento de Vigo/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Verlas en el Radar/ })).toHaveAttribute("href", "/radar?para_ti=1");
    // Sin cambios no hay nada que guardar.
    expect(guardar()).not.toBeInTheDocument();
  });

  it("los ajustes de la organización no se editan aquí: se ven y se enlazan", async () => {
    montar();
    await cargado();
    expect(await screen.findByText("SAP y Oracle")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Equipo › Empresa/ })).toHaveAttribute(
      "href",
      "/equipo?tab=organizacion#tecnologias",
    );
  });

  it("si el equipo no acota, la cuenta no habla de su ámbito", async () => {
    api.respuestas["GET /api/v1/organizations/7/settings"] = [200, { organization_id: 7, tecnologias: [] }];
    montar();
    await cargado();
    expect(await screen.findByText("Tu equipo no acota el Radar.")).toBeInTheDocument();
    expect(screen.getByText("De 583 por revisar.")).toBeInTheDocument();
  });

  it("sin ninguna abierta en el ámbito no dice «Todo en orden» ni culpa al perfil", async () => {
    const vacia = { ...PREVIA, para_ti: 0, total_scored: 0, chequeo: [], puntos: [], primeras: [] };
    api.respuestas[PREVIA_RUTA] = [200, vacia];
    montar();
    expect(await screen.findByText("De 0 por revisar en el ámbito de tu equipo.", {}, { timeout: 3000 })).toBeVisible();
    expect(screen.queryByText("Todo en orden.")).not.toBeInTheDocument();
    expect(screen.getByText("Ahora mismo no queda ninguna por revisar.")).toBeInTheDocument();
  });

  it("un perfil heredado dice de quién es, y el propio que nace de él es privado", async () => {
    api.respuestas[`GET ${PERFIL}`] = [200, { ...PERFIL_PROPIO, visibility: "organization", inherited: true }];
    montar();
    expect(await screen.findByText("Estás usando el perfil compartido de tu organización")).toBeInTheDocument();
    // No es suyo: no hay nada que eliminar.
    expect(screen.queryByRole("button", { name: "Eliminar mi perfil" })).not.toBeInTheDocument();
    expect(screen.getByRole("switch", { name: /Compartir con el equipo/ })).not.toBeChecked();

    ensuciar();
    fireEvent.click(guardar()!);
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({ visibility: "private", afinidad_keywords: ["sap"] });
  });
});

describe("cambiar lo que buscas", () => {
  it("pegar varias añade cada una, separando los CPV, y no viajan en la métrica", async () => {
    montar();
    await cargado();
    fireEvent.change(screen.getByLabelText("Añade una palabra o un CPV"), {
      target: { value: "s/4hana, 72267100-0; abap, SAP" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: "Añadir" })[0]);
    fireEvent.click(guardar()!);

    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({
      afinidad_keywords: ["sap", "servicios", "s/4hana", "abap"],
      cpvs: ["72000000", "72267100"],
    });
    // Son la estrategia comercial de quien las pone: se fija la forma exacta de lo que se mide.
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("perfil_configurado", { primera_vez: "si" }));
  });

  it("al teclear propone CPV por su nombre, y lo que abres propone palabras", async () => {
    montar();
    await cargado();
    fireEvent.change(screen.getByLabelText("Añade una palabra o un CPV"), { target: { value: "paquetes" } });
    fireEvent.click(await screen.findByRole("button", { name: "Añadir el CPV 48000000, Paquetes de software" }));
    fireEvent.click(boton("Añadir nómina"));
    expect(boton("Quitar el CPV 48000000")).toBeInTheDocument();
    expect(boton("Quitar nómina")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Añadir nómina" })).not.toBeInTheDocument();
  });

  it("apartar una palabra la quita de lo que haces, y se puede volver a ver", async () => {
    montar();
    await cargado();
    fireEvent.change(screen.getByLabelText("Aparta una palabra"), { target: { value: "servicios" } });
    fireEvent.click(screen.getAllByRole("button", { name: "Añadir" })[1]);
    expect(screen.queryByRole("button", { name: "Quitar servicios" })).not.toBeInTheDocument();
    fireEvent.click(boton("Volver a ver licencias"));
    fireEvent.click(guardar()!);
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({ afinidad_keywords: ["sap"], excluidas: ["servicios"] });
  });

  it("el rango salta entre importes redondos con el teclado", async () => {
    montar();
    await cargado();
    const maximo = screen.getByRole("slider", { name: "Importe máximo" });
    expect(maximo).toHaveAttribute("aria-valuetext", expect.stringMatching(/^5/));
    fireEvent.keyDown(maximo, { key: "ArrowRight" });
    fireEvent.click(guardar()!);
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({ importe_min: null, importe_max: 7_500_000 });
  });

  it("los pesos se cambian de un clic o de cinco en cinco, y siempre suman 100", async () => {
    montar();
    await cargado();
    fireEvent.click(boton("Contratos grandes"));
    expect(boton("Contratos grandes")).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(boton("Subir Plazo"));
    expect(boton("Contratos grandes")).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(guardar()!);
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({ weights: { importe: 40, plazo: 15, organo_anula_frecuente: 8 } });
  });
});

describe("el chequeo", () => {
  it("cada cosa por afinar se arregla con su botón", async () => {
    montar();
    await cargado();
    expect(screen.getByText("2 cosas por afinar")).toBeInTheDocument();
    fireEvent.click(boton(/^Quitarla: «servicios» trae de todo/));
    fireEvent.click(boton(/^Subir a 15/));
    fireEvent.click(guardar()!);
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({ afinidad_keywords: ["sap"], importe_max: 15_000_000 });
  });

  it("de una palabra que hoy no trae nada, avisa", async () => {
    api.respuestas[PREVIA_RUTA] = [
      200,
      { ...PREVIA, chequeo: [{ codigo: "palabra_sin_abiertas", termino: "abap", cuenta: 4 }] },
    ];
    api.respuestas["POST /api/v1/watchlist/rules"] = [201, { id: 3 }];
    montar();
    fireEvent.click(await screen.findByRole("button", { name: /^Avisarme/ }, { timeout: 3000 }));
    await waitFor(() => expect(api.llamadas("POST /api/v1/watchlist/rules")).toHaveLength(1));
    expect(api.llamadas("POST /api/v1/watchlist/rules")[0].cuerpo).toEqual({
      nombre: "abap",
      keyword: "abap",
      organization_id: 7,
    });
    // Aunque el chequeo tarde en enterarse, no se crea otra igual.
    expect(boton(/^Avisarme/)).toBeDisabled();
  });

  it("si el aviso no se pudo crear, se puede volver a pedir", async () => {
    api.respuestas[PREVIA_RUTA] = [
      200,
      { ...PREVIA, chequeo: [{ codigo: "palabra_sin_abiertas", termino: "abap", cuenta: 4 }] },
    ];
    api.respuestas["POST /api/v1/watchlist/rules"] = [500, {}];
    montar();
    fireEvent.click(await screen.findByRole("button", { name: /^Avisarme/ }, { timeout: 3000 }));
    await waitFor(() => expect(api.llamadas("POST /api/v1/watchlist/rules")).toHaveLength(1));
    await waitFor(() => expect(boton(/^Avisarme/)).toBeEnabled());
  });
});

describe("dónde", () => {
  const galicia = () => screen.getByRole("button", { name: /^Galicia: / });

  it("mientras no se sabe cuántas hay, la elegida está puesta y no dice que no hay ninguna", async () => {
    api.respuestas[`GET ${PERFIL}`] = [200, { ...PERFIL_PROPIO, ccaa: ["Galicia", "Baleares"] }];
    api.respuestas[PREVIA_RUTA] = [500, {}];
    montar();
    await screen.findByText("No se pudo calcular qué es para ti", {}, { timeout: 3000 });
    expect(galicia()).toHaveAttribute("aria-pressed", "true");
    expect(galicia()).toHaveAccessibleName(/sin calcular/);
    expect(screen.getByRole("button", { name: /Baleares: / })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("¿echas en falta alguna?", () => {
  async function buscarEnaire() {
    api.respuestas["GET /api/v1/licitaciones"] = [
      200,
      { items: [{ id_externo: "L9", titulo: "Plataforma de nómina", organo_contratacion: "ENAIRE" }], total: 1 },
    ];
    montar();
    await cargado();
    fireEvent.change(screen.getByLabelText("¿Echas en falta alguna?"), { target: { value: "enaire" } });
    fireEvent.click(await screen.findByRole("button", { name: /ENAIRE/ }));
    return screen.findByRole("dialog", { name: "Por qué es para ti o no" });
  }

  it("pulsar dos veces en trabajar en su comunidad no la quita", async () => {
    api.respuestas[`POST ${PERFIL}/encaje`] = [
      200,
      { ...ENCAJE, encaje: "zona", arreglo: { campo: "ccaa", valor: "Galicia" } },
    ];
    const ficha = await buscarEnaire();
    const arreglar = await within(ficha).findByRole("button", { name: "Añadirla" });
    fireEvent.click(arreglar);
    fireEvent.click(arreglar);
    expect(screen.getByRole("button", { name: /^Galicia: / })).toHaveAttribute("aria-pressed", "true");
  });

  it("al cerrar la ficha, el foco vuelve a la fila que la abrió", async () => {
    montar();
    await cargado();
    const fila = boton(/Ayuntamiento de Vigo/);
    fila.focus();
    fireEvent.click(fila);
    const ficha = await screen.findByRole("dialog", { name: "Por qué es para ti o no" });
    expect(ficha).toHaveFocus();
    fireEvent.keyDown(ficha, { key: "Escape" });
    expect(fila).toHaveFocus();
  });

  it("se abre ya en su lado, sin esperar a que llegue para saberlo", async () => {
    montar();
    await cargado();
    fireEvent.click(boton(/Ayuntamiento de Vigo/));
    const ficha = await screen.findByRole("dialog", { name: "Por qué es para ti o no" });
    const lado = ficha.className;
    await within(ficha).findByText("Encaja por sap, pero pasa de tu máximo.");
    expect(ficha.className).toBe(lado);
  });

  it("dice por qué no te llega y el cambio que la trae", async () => {
    const ficha = await buscarEnaire();
    expect(await within(ficha).findByText("Encaja por sap, pero pasa de tu máximo.")).toBeInTheDocument();
    expect(ficha).toHaveFocus();
    // Se pregunta con el perfil que hay en pantalla.
    expect(api.llamadas(`POST ${PERFIL}/encaje`)[0]).toMatchObject({
      url: `${PERFIL}/encaje?licitacion_id=L9`,
      cuerpo: { importe_max: 5_000_000, afinidad_keywords: ["sap", "servicios"] },
    });
    fireEvent.click(within(ficha).getByRole("button", { name: /^Subirlo a 15/ }));
    expect(guardar()).toBeInTheDocument();

    fireEvent.keyDown(ficha, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // El resultado que la abrió ya no está: el foco no se cae al documento.
    expect(document.body).not.toHaveFocus();
  });
});

describe("la vista previa", () => {
  it("se pide con lo que hay en pantalla, sin guardar nada, y dice cuánto sube cada una", async () => {
    montar();
    await cargado();
    const previas = () => api.llamadas(PREVIA_RUTA);
    // Una sola, y con el perfil guardado: no con los valores por defecto.
    expect(previas()).toHaveLength(1);
    expect(previas()[0].cuerpo).toMatchObject({ afinidad_keywords: ["sap", "servicios"], organization_id: 7 });
    expect(previas()[0].cuerpo).not.toHaveProperty("visibility");

    ensuciar();
    expect(screen.getByText("Sube 2")).toBeInTheDocument();
    await waitFor(() => expect(previas()).toHaveLength(2), { timeout: 3000 });
    expect(previas()[1].cuerpo).toMatchObject({ afinidad_keywords: ["sap"] });
    expect(guardados()).toHaveLength(0);

    // Guardarlo vuelve a preguntar: lo guardado ya es otro.
    fireEvent.click(guardar()!);
    await waitFor(() => expect(previas().length).toBeGreaterThan(2), { timeout: 3000 });
  });

  it("si falla lo dice, y el perfil se sigue pudiendo cambiar", async () => {
    api.respuestas[PREVIA_RUTA] = [500, {}];
    montar();
    expect(await screen.findByText("No se pudo calcular qué es para ti", {}, { timeout: 3000 })).toBeInTheDocument();
    ensuciar();
    expect(guardar()).toBeEnabled();
  });
});

describe("nada se pierde ni se borra sin avisar", () => {
  it("si el perfil no carga no hay formulario que guardar encima, y reintentar lo trae", async () => {
    api.respuestas[`GET ${PERFIL}`] = [503, {}];
    montar();
    expect(await screen.findByText("No se pudo cargar tu perfil")).toBeInTheDocument();
    expect(screen.queryByLabelText("Añade una palabra o un CPV")).not.toBeInTheDocument();
    // Tampoco se previsualiza un perfil que no es el suyo.
    await new Promise((resolver) => setTimeout(resolver, RETRASO_VISTA_PREVIA_MS + 200));
    expect(api.llamadas(PREVIA_RUTA)).toHaveLength(0);

    api.respuestas[`GET ${PERFIL}`] = [200, PERFIL_PROPIO];
    fireEvent.click(boton("Reintentar"));
    expect(await cargado()).toBeInTheDocument();
  });

  it("si falla el refresco tras aplicar una propuesta, no se guarda sobre los pesos viejos", async () => {
    const dimension = {
      dimension: "importe",
      peso_actual: 20,
      peso_propuesto: 24,
      media_ganadas: 71,
      media_perdidas: 52,
    };
    api.respuestas[`GET ${PESOS_RUTA}`] = [
      200,
      {
        ...respuestaDeContrato(PESOS_RUTA),
        estado: "propuesta",
        fuente: "cierres",
        dimensiones: [{ ...dimension, delta: 19 }],
      },
    ];
    api.respuestas[`POST ${PESOS_RUTA}/apply`] = [200, { pesos: {}, n_cierres: 24, organization_id: 7 }];
    montar();
    await cargado();
    const aplicar = await screen.findByRole("button", { name: "Aplicar la propuesta" });

    // Con cambios sin guardar se perderían: primero se guardan o se descartan.
    ensuciar();
    expect(aplicar).toBeDisabled();
    fireEvent.click(boton("Descartar"));
    await waitFor(() => expect(aplicar).toBeEnabled());

    // La propuesta se escribe en el servidor, pero el GET que la traería falla.
    api.respuestas[`GET ${PERFIL}`] = [503, {}];
    fireEvent.click(aplicar);
    fireEvent.click(boton(/¿Aplicar estos pesos/));
    expect(await screen.findByText("No se pudo actualizar tu perfil")).toBeInTheDocument();
    ensuciar();
    expect(await screen.findByText("Vuelve a cargar tu perfil para poder guardar.")).toBeInTheDocument();
    expect(guardar()).toBeDisabled();
  });

  it("eliminar el perfil pide confirmación", async () => {
    montar();
    await cargado();
    fireEvent.click(boton("Eliminar mi perfil"));
    expect(api.llamadas(`DELETE ${PERFIL}`)).toHaveLength(0);
    fireEvent.click(boton("Sí, eliminar"));
    await waitFor(() => expect(api.llamadas(`DELETE ${PERFIL}`)).toHaveLength(1));
    expect(api.llamadas(`DELETE ${PERFIL}`)[0].url).toBe(`${PERFIL}?organization_id=7`);
  });

  it("cambiar de pestaña no pierde los cambios, y descartar vuelve a lo guardado", async () => {
    montar();
    await cargado();
    ensuciar();
    fireEvent.click(screen.getByRole("tab", { name: "Avisos" }));
    expect(guardar()).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Qué busco" }));
    expect(screen.queryByRole("button", { name: "Quitar servicios" })).not.toBeInTheDocument();
    fireEvent.click(boton("Descartar"));
    expect(await screen.findByRole("button", { name: "Quitar servicios" })).toBeInTheDocument();
    expect(guardar()).not.toBeInTheDocument();
    expect(guardados()).toHaveLength(0);
  });

  it("salir por un enlace de la consola con cambios se para a preguntar", async () => {
    montar();
    await cargado();
    ensuciar();
    const enlace = screen.getByRole("link", { name: /Equipo › Empresa/ });
    const clic = createEvent.click(enlace, { button: 0 });
    fireEvent(enlace, clic);
    expect(clic.defaultPrevented).toBe(true);
    expect(await screen.findByRole("dialog", { name: "Tienes cambios sin guardar" })).toBeInTheDocument();
  });

  it("un guardado fallido no cuenta como activación, y los cambios siguen ahí", async () => {
    api.respuestas[`PUT ${PERFIL}`] = [500, {}];
    montar();
    await cargado();
    ensuciar();
    fireEvent.click(guardar()!);
    await waitFor(() => expect(guardados()).toHaveLength(1));
    await waitFor(() => expect(guardar()).toBeEnabled());
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});

describe("la primera vez", () => {
  const EMPRESA = {
    empresa_id: 41,
    nombre_canonico: "Consultora Norte",
    nif_canonico: "B12345678", // pragma: allowlist secret -- NIF de prueba
    n_adjudicaciones: 38,
  };

  beforeEach(() => {
    Object.assign(api.respuestas, perfilEnServidor({ inherited: false, visibility: "private" }));
    api.respuestas["GET /api/v1/empresas"] = [200, { items: [EMPRESA] }];
  });
  async function elegirEmpresa() {
    montar();
    fireEvent.change(await screen.findByLabelText("Tu empresa o su NIF"), { target: { value: "norte" } });
    fireEvent.click(await screen.findByRole("button", { name: /Consultora Norte/ }));
  }

  it("lo que ha ganado tu empresa propone el perfil, y se guarda lo que dejas marcado", async () => {
    await elegirEmpresa();
    expect(await screen.findByRole("checkbox", { name: "sap 21 contratos" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: /^formación/ })).not.toBeChecked();
    expect(await screen.findByText(/Lo dicen tus 38 contratos/, {}, { timeout: 3000 })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: /^formación/ }));
    fireEvent.click(screen.getByRole("checkbox", { name: /^Galicia/ }));
    expect(guardados()).toHaveLength(0);
    fireEvent.click(boton("Usar este perfil"));
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({
      afinidad_keywords: ["sap", "formación"],
      cpvs: ["72267100"],
      ccaa: null,
      importe_min: 50_000,
      importe_max: 2_000_000,
      weights: null,
    });
    // Ya no es la primera vez: sigue en «Qué busco», con lo que ha marcado.
    expect(await screen.findByRole("button", { name: "Quitar formación" })).toBeInTheDocument();
    expect(guardar()).not.toBeInTheDocument();
  });

  it("si no se puede calcular lo que hay para ti, lo dice y se reintenta", async () => {
    api.respuestas[PREVIA_RUTA] = [500, {}];
    montar();
    expect(await screen.findByText("No se pudo calcular qué es para ti", {}, { timeout: 3000 })).toBeInTheDocument();
    api.respuestas[PREVIA_RUTA] = [200, PREVIA];
    fireEvent.click(boton("Reintentar"));
    expect(await screen.findByText(/Hoy hay 583 por revisar/)).toBeInTheDocument();
  });

  it("quien empieza en blanco y mira otra pestaña vuelve donde estaba", async () => {
    montar();
    fireEvent.click(await screen.findByRole("button", { name: "Empezar en blanco" }));
    fireEvent.click(screen.getByRole("tab", { name: "Avisos" }));
    fireEvent.click(screen.getByRole("tab", { name: "Qué busco" }));
    expect(await screen.findByLabelText("Añade una palabra o un CPV")).toBeInTheDocument();
  });

  it("un perfil guardado sin palabras no es la primera vez", async () => {
    api.respuestas[`GET ${PERFIL}`] = [200, { ...PERFIL_PROPIO, afinidad_keywords: [], cpvs: [] }];
    montar();
    expect(await screen.findByLabelText("Añade una palabra o un CPV")).toBeInTheDocument();
    expect(screen.queryByLabelText("Tu empresa o su NIF")).not.toBeInTheDocument();
  });

  it("si la empresa no ha ganado nada lo dice y deja empezar en blanco", async () => {
    api.respuestas[`GET ${PERFIL}/propuesta`] = [
      200,
      { ...PROPUESTA, contratos: 0, palabras: [], cpvs: [], comunidades: [] },
    ];
    await elegirEmpresa();
    expect(await screen.findByText(/Consultora Norte no tiene contratos públicos/)).toBeInTheDocument();
    fireEvent.click(boton("Empezar en blanco"));
    expect(await screen.findByLabelText("Añade una palabra o un CPV")).toBeInTheDocument();
  });
});
