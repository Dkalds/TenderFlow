/**
 * Los dos formularios de reglas —el alta rápida y el panel de edición— y el
 * alta prellenada desde otras pantallas. Se montan sobre la página entera
 * porque el estado del alta vive en `useMiWatchlist`.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));
const { registrarEvento } = vi.hoisted(() => ({ registrarEvento: vi.fn() }));
vi.mock("@/lib/analytics", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/analytics")>()),
  registrarEvento,
}));

import MiWatchlistPage from "@/app/(dashboard)/mi-watchlist/page";
// La página los carga aparte: aquí ya están, para que el primer test no espere a compilarlos.
import "@/app/(dashboard)/mi-watchlist/_components/vigilancia";
import "@/app/(dashboard)/mi-watchlist/_components/nueva-por-frase";
import { useOrganizationStore } from "@/hooks/use-organization";
import { irA } from "@/test/navegacion-superficial";
import { conProveedores } from "@/test/proveedores";
import { respuesta, servir } from "@/test/respuesta-api";
import { regla } from "./regla";

const RULE = regla({ id: 42, nombre: "SAP en Madrid", match_count: 7, email: "user@example.com" });

const META = {
  ccaa: ["Madrid"],
  procedimiento: [{ codigo: "6", etiqueta: "Contrato menor", descripcion: "" }],
  tipo_contrato: [{ codigo: "2", etiqueta: "Servicios", descripcion: "" }],
  provincia: [{ nombre: "Sevilla", ccaa: "Andalucía" }],
};

/** Ocho semanas, antiguas primero. */
const PREVIA = {
  total: 12,
  serie_semanal: Array.from({ length: 8 }, (_, i) => ({
    semana: new Date(Date.UTC(2026, 6, 6 + 7 * i)).toISOString().slice(0, 10),
    n: 60 + i,
  })),
  umbral_semanal: 50,
  ruido_alto: true,
  revision: null,
};

const REVISION = {
  desde: "2026-06-01",
  analizadas: 1,
  limite_adjudicaciones: 200,
  recuperadas: 0,
  perdidas: 0,
  media_semanal_actual: 2,
  media_semanal_simulada: 63.5,
  omitidas: [
    {
      id_externo: "EXP-1",
      titulo: "Soporte técnico",
      empresa: "Rival",
      adjudicacion: "2026-07-20",
      llegada_tardia: true,
      exclusiones: ["Comunidad: Madrid"],
      exclusiones_simuladas: [],
    },
  ],
};

/** Lo que se ha escrito: todo lo que no es un GET. */
const peticiones: Array<{ method: string; url: string; body: Record<string, unknown> }> = [];

function montar(rules: object[] = [RULE], estadoOrganizaciones = 200) {
  const rutas: Record<string, unknown> = {
    "GET /api/v1/watchlist/rules": { items: rules },
    "GET /api/v1/meta/filters": META,
    "POST /api/v1/watchlist/rules": { id: 99 },
    "POST /api/v1/watchlist/rules/preview": PREVIA,
    "POST /api/v1/watchlist/rules/preview?comparar_regla_id=42": { ...PREVIA, revision: REVISION },
  };
  servir((url, method, init) => {
    if (method !== "GET") peticiones.push({ method, url, body: JSON.parse(String(init?.body ?? "{}")) });
    // Sin equipos: la organización activa es la personal, que resuelve el backend.
    if (url === "/api/v1/organizations") return respuesta(estadoOrganizaciones, []);
    return rutas[`${method} ${url}`] ?? { items: [] };
  });
  return render(<MiWatchlistPage />, { wrapper: conProveedores() });
}

type Zona = Pick<typeof screen, "getByLabelText">;
const escribir = (campo: string, value: string, zona: Zona = screen) =>
  fireEvent.change(zona.getByLabelText(campo), { target: { value } });

/** «Añadir regla» espera a saber la organización activa: se pulsa cuando se puede. */
async function pulsarAnadir() {
  const boton = screen.getByRole("button", { name: /Añadir regla/ });
  await waitFor(() => expect(boton).toBeEnabled());
  fireEvent.click(boton);
}

/** Pulsa «Añadir regla» y devuelve la única petición que manda. */
async function crear() {
  await pulsarAnadir();
  await waitFor(() => expect(peticiones).toHaveLength(1));
  return peticiones[0];
}

beforeEach(() => {
  peticiones.length = 0;
  irA("/mi-watchlist");
  useOrganizationStore.setState({ ultimaPorDefecto: undefined });
});

/** La placa de una regla en el faro: pulsarla abre su ficha. */
const placa = (nombre: string) => screen.findByRole("button", { name: new RegExp(`abiertas de\\s*${nombre}`) });

it("la ficha de cada regla dice a qué correo avisa, o que solo avisa en la aplicación", async () => {
  montar([RULE, { ...RULE, id: 43, nombre: "Nube", email: null }]);

  fireEvent.click(await placa("SAP en Madrid"));
  expect(screen.getByText("user@example.com")).toBeInTheDocument();
  fireEvent.click(await placa("Nube"));
  expect(screen.getByText("Solo notificaciones en Outvey")).toBeInTheDocument();
  expect(screen.queryByText("user@example.com")).toBeNull();
});

describe("Nueva regla", () => {
  /** Una regla nueva se escribe con una frase; de ahí se pasa al formulario con todos los criterios. */
  async function abrirAlta(estadoOrganizaciones?: number) {
    montar([RULE], estadoOrganizaciones);
    fireEvent.click(await screen.findByRole("button", { name: "Nueva regla" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Rellenar por campos/ }));
    // El botón pulsado ya no está: el foco pasa al panel que ha abierto.
    expect(await screen.findByRole("region", { name: "Nueva regla de seguimiento" })).toHaveFocus();
    return screen.findByLabelText("Palabra clave");
  }

  it("un importe negativo se explica debajo del campo y no crea nada", async () => {
    await abrirAlta();
    escribir("Palabra clave", "SAP");
    escribir("Importe mínimo", "-5");
    await pulsarAnadir();

    expect(await screen.findByText(/Escribe un importe en euros/)).toHaveAttribute("id", "wl-importe-error");
    expect(screen.getByLabelText("Importe mínimo")).toHaveAttribute("aria-describedby", "wl-importe-error");
    expect(peticiones).toEqual([]);
  });

  it("Enter sin ningún criterio avisa en el campo en vez de callar", async () => {
    const keyword = await abrirAlta();
    fireEvent.keyDown(keyword, { key: "Enter" });

    expect(await screen.findByText("Escribe una palabra clave o elige otro criterio.")).toHaveAttribute(
      "id",
      "wl-keyword-error",
    );
    expect(keyword).toHaveAttribute("aria-invalid", "true");
    expect(peticiones).toEqual([]);
  });

  // Que las organizaciones no carguen no deja el botón esperando para siempre.
  it.each([200, 503])("crea con las claves del DTO y vacía el formulario (organizaciones: %i)", async (estado) => {
    const keyword = await abrirAlta(estado);
    escribir("Palabra clave", " SAP ");
    escribir("Importe mínimo", "1500.5");

    expect(await crear()).toMatchObject({
      method: "POST",
      url: "/api/v1/watchlist/rules",
      body: { nombre: "SAP", keyword: "SAP", cpv: null, min_importe: 1500.5, frequency: "daily" },
    });
    await waitFor(() => expect(keyword).toHaveValue(""));
  });

  it("crear tras ver el aviso de ruido manda ruido_avisado; sin vista previa no lo manda", async () => {
    await abrirAlta();
    escribir("Palabra clave", "ERP");
    fireEvent.click(screen.getByRole("button", { name: /Ver cuántas alertas daría/ }));
    // Por texto y no por `status`: el vacío de «Resultados de tus reglas» también lo es.
    expect((await screen.findByText(/va a hacer ruido/)).closest('[role="status"]')).not.toBeNull();

    await pulsarAnadir();
    await waitFor(() =>
      expect(registrarEvento).toHaveBeenCalledWith("regla_creada", expect.objectContaining({ ruido_avisado: "si" })),
    );

    registrarEvento.mockClear();
    escribir("Palabra clave", "CRM");
    await pulsarAnadir();
    await waitFor(() => expect(registrarEvento).toHaveBeenCalledWith("regla_creada", expect.anything()));
    expect(registrarEvento.mock.calls[0][1]).not.toHaveProperty("ruido_avisado");
  });
});

// Abrir el Sheet de Radix y rellenarlo pasa de los 5 s por defecto cuando la
// suite entera corre en paralelo; aislado tarda ~1 s.
describe("Editar regla", { timeout: 20_000 }, () => {
  async function abrirEdicion(cambios: Partial<Record<keyof typeof RULE, null>> = {}) {
    montar([{ ...RULE, ...cambios }]);
    fireEvent.click(await placa("SAP en Madrid"));
    const editar = await screen.findByRole("button", { name: "Editar regla" });
    act(() => editar.focus());
    fireEvent.click(editar);
    return { editar, dialogo: within(await screen.findByRole("dialog")) };
  }
  type Dialogo = Awaited<ReturnType<typeof abrirEdicion>>["dialogo"];
  const guardar = (dialogo: Dialogo) => fireEvent.click(dialogo.getByRole("button", { name: "Guardar cambios" }));

  it("se abre con los valores de la regla y guarda con un PUT lo cambiado y lo que no", async () => {
    const { dialogo } = await abrirEdicion();
    expect(dialogo.getByLabelText("Palabra clave")).toHaveValue("SAP");
    expect(dialogo.getByLabelText("Filtro CPV")).toHaveValue("72000000");
    expect(dialogo.getByLabelText("Importe mínimo")).toHaveDisplayValue("50000");
    expect(dialogo.getByText(/Entrega por email a/)).toBeInTheDocument();

    escribir("Palabra clave", "SAP S/4HANA", dialogo);
    guardar(dialogo);
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({
      method: "PUT",
      url: "/api/v1/watchlist/rules/42",
      body: { keyword: "SAP S/4HANA", cpv: "72000000" },
    });
  });

  it("«Probar regla» enseña cuántas casarían, el ruido y lo que se habría perdido, sin guardar", async () => {
    const { dialogo } = await abrirEdicion();
    fireEvent.click(dialogo.getByRole("button", { name: /Probar regla/ }));

    expect(await screen.findByText(/12 licitación\(es\) coincidirían hoy/)).toBeInTheDocument();
    // La serie va en una tabla para el lector; el aviso lo decide el servidor.
    const tabla = screen.getByRole("table", { name: "Coincidencias por semana" });
    expect(within(tabla).getAllByRole("row")).toHaveLength(1 + 8 + 1);
    expect(dialogo.getByRole("status")).toHaveTextContent(/esta regla va a hacer ruido/);
    const revision = screen.getByRole("region", { name: "Oportunidades omitidas" });
    fireEvent.click(within(revision).getByText(/Ver exclusiones/));
    expect(revision).toHaveTextContent(/Comunidad: Madrid/);
    expect(revision).toHaveTextContent(/La primera captura llegó con el plazo vencido/);
    expect(screen.getByText(/No confirma que se enviaran avisos/)).toBeInTheDocument();

    escribir("Palabra clave", "BI", dialogo);
    await waitFor(() => expect(revision).not.toBeInTheDocument());
    expect(peticiones.map((p) => p.method)).not.toContain("PUT");
  });

  it("«Probar regla» también valida antes de preguntar", async () => {
    const { dialogo } = await abrirEdicion();
    // `type="number"`: el navegador ya descarta lo que no es un número, así
    // que lo que llega al esquema y hay que parar es el signo.
    escribir("Importe mínimo", "-1", dialogo);
    fireEvent.click(dialogo.getByRole("button", { name: /Probar regla/ }));

    expect(await dialogo.findByText(/Escribe un importe en euros/)).toHaveAttribute("id", "edit-wl-importe-error");
    expect(peticiones).toEqual([]);
  });

  it("un plazo fuera de 0-365 no se guarda y su error va antes que la nota", async () => {
    const { dialogo } = await abrirEdicion({ email: null, cpv: null, ccaa: null });
    expect(dialogo.getByText(/Sin email de entrega/)).toBeInTheDocument();
    const plazo = dialogo.getByLabelText("Plazo mínimo (días)");
    fireEvent.change(plazo, { target: { value: "400" } });
    guardar(dialogo);

    expect(await dialogo.findByText("Escribe un número entero entre 0 y 365.")).toHaveAttribute(
      "id",
      "edit-wl-plazo-error",
    );
    expect(plazo).toHaveAttribute("aria-describedby", "edit-wl-plazo-error edit-wl-plazo-ayuda");
    expect(peticiones).toEqual([]);

    // Tras el primer intento revalida al escribir: corregirlo quita el error.
    fireEvent.change(plazo, { target: { value: "15" } });
    await waitFor(() => expect(dialogo.queryByText(/número entero entre 0 y 365/)).toBeNull());
    expect(plazo).toHaveAttribute("aria-describedby", "edit-wl-plazo-ayuda");

    guardar(dialogo);
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({ method: "PUT", body: { keyword: "SAP", cpv: null, plazo_min_dias: 15 } });
  });

  it("un rango al revés no se guarda y se explica en su extremo final", async () => {
    const { dialogo } = await abrirEdicion();
    // Leído como 500 €, este rango pasaría por bueno.
    escribir("Importe mínimo", "500.000", dialogo);
    escribir("Importe máximo", "100000", dialogo);
    escribir("Cierra desde", "2027-12-31", dialogo);
    escribir("Cierra hasta", "2027-01-01", dialogo);
    guardar(dialogo);

    expect(await dialogo.findByText("El máximo no puede ser menor que el mínimo.")).toHaveAttribute(
      "id",
      "edit-wl-importe-max-error",
    );
    expect(dialogo.getByText("La fecha final no puede ser anterior a la inicial.")).toHaveAttribute(
      "id",
      "edit-wl-cierre-hasta-error",
    );
    expect(peticiones).toEqual([]);

    escribir("Importe máximo", "900000", dialogo);
    escribir("Cierra hasta", "2028-01-31", dialogo);
    guardar(dialogo);
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({
      method: "PUT",
      body: { min_importe: 500000, max_importe: 900000, cierre_desde: "2027-12-31", cierre_hasta: "2028-01-31" },
    });
  });

  it("una regla puede pedir solo las que parece que vuelven a salir", async () => {
    const { dialogo } = await abrirEdicion();
    fireEvent.click(dialogo.getByRole("combobox", { name: "Segunda convocatoria" }));
    fireEvent.click(await screen.findByRole("option", { name: "Solo las que lo parecen" }));
    guardar(dialogo);
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0]).toMatchObject({ method: "PUT", body: { solo_relanzadas: true } });
  });

  it("al cerrar, el foco vuelve al botón que abrió la hoja", async () => {
    const { editar, dialogo } = await abrirEdicion();
    expect(editar).not.toHaveFocus();

    fireEvent.click(dialogo.getByRole("button", { name: "Cancelar" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(editar).toHaveFocus());
  });
});

describe("Alta desde el Investigador", () => {
  const PREFILL = {
    q: "limpieza",
    organo: "Ayuntamiento de Valencia",
    procedimiento: "6",
    plazo_min_dias: "0",
    importe_max: "500000",
    provincia: "sevilla",
    cierre_hasta: "2027-12-31",
  };
  const llegarCon = (prefill: Record<string, string>) =>
    irA(`/mi-watchlist?${new URLSearchParams({ prefill: JSON.stringify(prefill) })}`);
  function montarCon(prefill: Record<string, string> = PREFILL) {
    llegarCon(prefill);
    montar();
  }

  it("enseña los criterios que trae sin campo propio, y los guarda con la regla", async () => {
    montarCon();

    expect(await screen.findByText("Órgano: Ayuntamiento de Valencia")).toBeInTheDocument();
    expect(await screen.findByText("Procedimiento: Contrato menor")).toBeInTheDocument();
    for (const criterio of ["En plazo", "Provincia: Sevilla", /^Hasta 500\.000/, "Cierran hasta el 31 dic 2027"]) {
      expect(screen.getByText(criterio)).toBeInTheDocument();
    }

    expect((await crear()).body).toMatchObject({
      keyword: "limpieza",
      organo: "Ayuntamiento de Valencia",
      procedimiento: "6",
      plazo_min_dias: 0,
      max_importe: 500000,
      provincia: "Sevilla",
      cierre_desde: null,
      cierre_hasta: "2027-12-31",
    });
    // La siguiente regla no los hereda.
    await waitFor(() => expect(screen.queryByText(/Además filtra por/)).toBeNull());
  });

  it("«Quitar» los deja fuera de la regla", async () => {
    montarCon();
    fireEvent.click(await screen.findByRole("button", { name: "Quitar" }));
    expect(screen.queryByText(/Además filtra por/)).toBeNull();

    expect((await crear()).body).toMatchObject({
      keyword: "limpieza",
      organo: null,
      procedimiento: null,
      plazo_min_dias: null,
      max_importe: null,
      provincia: null,
      cierre_hasta: null,
    });
  });

  it("un mínimo por encima del máximo que trae se explica en el campo y no crea nada", async () => {
    montarCon();
    await screen.findByLabelText("Importe mínimo");
    escribir("Importe mínimo", "600000");
    await pulsarAnadir();

    expect(await screen.findByText("El mínimo no puede ser mayor que el máximo.")).toHaveAttribute(
      "id",
      "wl-importe-error",
    );
    expect(peticiones).toEqual([]);
  });

  it("al elegir otra comunidad, la provincia que trae se quita: juntas no casan con nada", async () => {
    montarCon();
    await screen.findByText("Provincia: Sevilla");
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Comunidad autónoma" }), { key: "ArrowDown" });
    fireEvent.click(await screen.findByRole("option", { name: "Madrid" }));
    await waitFor(() => expect(screen.queryByText("Provincia: Sevilla")).toBeNull());

    expect((await crear()).body).toMatchObject({ ccaa: "Madrid", provincia: null });
  });

  it("una provincia que el catálogo no conoce no se manda, y se dice", async () => {
    // El ámbito del listado admite varias, y la API solo una y con su nombre.
    montarCon({ ...PREFILL, provincia: "Sevilla,Cádiz" });
    await screen.findByText("Procedimiento: Contrato menor");
    expect(screen.queryByText(/^Provincia:/)).toBeNull();
    expect(screen.getByText(/«Sevilla,Cádiz»: una regla no puede guardarla/)).toBeInTheDocument();

    expect((await crear()).body).toMatchObject({ keyword: "limpieza", provincia: null });
  });

  it("desde Renovaciones llegan también el CPV, a su campo, y el tipo de contrato, a la vista (CU-43)", async () => {
    montarCon({ tecnologia: "SAP", cpv: "722", tipo_contrato: "2" });

    expect(await screen.findByLabelText(/CPV/)).toHaveValue("722");
    expect(await screen.findByText("Contrato: Servicios")).toBeInTheDocument();
    expect(screen.getByText(/de los contratos de ese segmento que vencen/)).toBeInTheDocument();

    expect((await crear()).body).toMatchObject({ tecnologia: "SAP", cpv: "722", tipo_contrato: "2" });
  });

  it("si el prefill llega con la pantalla ya abierta, el alta se abre con él", async () => {
    montar();
    await placa("SAP en Madrid");
    expect(screen.queryByLabelText(/Palabra clave/)).toBeNull();

    act(() => llegarCon(PREFILL));
    expect(await screen.findByLabelText(/Palabra clave/)).toHaveValue("limpieza");
  });
});
