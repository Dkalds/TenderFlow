/**
 * CU-59 — importar las ofertas pasadas desde la hoja de la empresa, con la API doblada
 * en `fetch` y los hooks de verdad: se fija qué se manda en cada paso y qué se ve.
 */
import { useQuery } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { BotonImportarHistorico } from "@/components/pursuits/importar-historico/boton";
import type { Schemas } from "@/lib/api-types";
import { pursuitKeys } from "@/lib/query-keys";
import { conProveedores } from "@/test/proveedores";
import { callUrl, respuesta, servir } from "@/test/respuesta-api";
// Una respuesta real de la API: `make check-api-contract` la valida contra su esquema.
import HOJA from "@/test/fixtures/historico-lectura.json";

const guardarFichero = vi.hoisted(() => vi.fn());
vi.mock("@/lib/export", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/export")>()),
  guardarFichero,
}));
const rol = vi.hoisted(() => ({ puedeEscribir: true }));
vi.mock("@/hooks/use-organization", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-organization")>()),
  useActiveOrganizationId: () => 7,
  usePuedeEscribir: () => rol.puedeEscribir,
}));

type Entrada = Schemas["HistoricoIn"];
type Revisada = Schemas["FilaRevisada"];

const expediente = (id: string, organo: string) => ({
  licitacion_id: id,
  expediente: id,
  titulo: `Soporte ${id}`,
  organo,
  fecha_publicacion: "2024-01-10",
});

/** La API: casa la 2 con `EXP-A`, da a elegir en la 3 y no encuentra la 4. */
function revisar({ filas, resultados = {}, confirmar }: Entrada): Schemas["RevisionHistorico"] {
  const [dos, tres] = filas;
  const lista = confirmar ? "creada" : "crear";
  const casada = (n: number, id: string): Revisada => ({
    n,
    situacion: lista,
    expediente: expediente(id, "Órgano"),
    status: "won",
    fecha_presentacion: "2024-03-12",
  });
  return {
    organization_id: 7,
    confirmada: confirmar,
    sin_reconocer: resultados.Descartada ? [] : [{ texto: "Descartada", filas: 1 }],
    filas: [
      casada(dos.n, "EXP-A"),
      resultados.Descartada && tres.licitacion_id
        ? casada(tres.n, tres.licitacion_id)
        : {
            n: tres.n,
            situacion: resultados.Descartada ? "elegir" : "dato",
            nota: resultados.Descartada ? "Ninguno con ese número es de «Diputación»." : "No sabemos en qué quedó.",
            candidatos: resultados.Descartada ? [expediente("EXP-B", "Diputación de Cádiz")] : [],
          },
      { n: 4, situacion: "sin_expediente", nota: "En Outvey no hay ningún expediente «99/2020»." },
    ],
  };
}

function abrir(historico: (body: Entrada) => unknown = revisar, lectura: unknown = HOJA) {
  const api = servir((url, _metodo, init) => {
    if (url === "/api/v1/pursuits/historico/lectura?organization_id=7") return lectura;
    if (url === "/api/v1/pursuits/historico") return historico(JSON.parse(String(init?.body)) as Entrada);
    return respuesta(404, {});
  });
  render(<BotonImportarHistorico />, { wrapper: conProveedores() });
  fireEvent.click(screen.getByRole("button", { name: "Importar histórico" }));
  return () =>
    api.mock.calls
      .filter((call) => callUrl(call) === "/api/v1/pursuits/historico")
      .map((call) => JSON.parse(String(call[1]?.body)) as Entrada);
}

async function subir(fichero = new File(["a;b"], "ofertas.csv")) {
  fireEvent.change(await screen.findByLabelText("Hoja con las ofertas"), { target: { files: [fichero] } });
}

const pulsar = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const elegir = (campo: string, value: string) => fireEvent.change(screen.getByLabelText(campo), { target: { value } });

beforeEach(() => {
  rol.puedeEscribir = true;
  guardarFichero.mockReset();
});

describe("importar el histórico de ofertas (CU-59)", () => {
  it("va de la hoja a las oportunidades sin dar nada por bueno hasta confirmar", async () => {
    const enviado = abrir();
    expect(await screen.findByRole("link", { name: "Descargar plantilla" })).toHaveAttribute(
      "href",
      "/plantilla-historico-ofertas.csv",
    );
    await subir();

    // Las columnas reconocidas vienen puestas; la que falta se elige y enseña lo que lleva.
    expect(await screen.findByLabelText("Número de expediente")).toHaveValue("0");
    expect(screen.getByLabelText("Fecha de presentación")).toHaveValue("");
    elegir("Fecha de presentación", "2");
    expect(screen.getByText("Por ejemplo, «12/03/2024»")).toBeInTheDocument();
    pulsar("Comprobar las ofertas");

    expect(await screen.findByText(/De 3 filas se importará 1\. Todavía no se ha guardado nada\./)).toBeVisible();
    expect(enviado()).toHaveLength(1);
    expect(enviado()[0]).toMatchObject({ organization_id: 7, confirmar: false, resultados: {} });
    expect(enviado()[0].filas[0]).toMatchObject({ n: 2, expediente: "23/2024", fecha_presentacion: "12/03/2024" });

    // Una palabra con significado y un expediente elegido piden comprobar antes de importar.
    fireEvent.change(screen.getByLabelText(/«Descartada»/), { target: { value: "perdida" } });
    pulsar("Comprobar de nuevo");
    const candidatos = await screen.findByLabelText("Expediente de la fila 3");
    expect(within(candidatos).getByRole("option", { name: /Diputación de Cádiz · EXP-B/ })).toBeInTheDocument();
    fireEvent.change(candidatos, { target: { value: "EXP-B" } });
    expect(screen.queryByRole("button", { name: /^Importar/ })).not.toBeInTheDocument();
    pulsar("Comprobar de nuevo");

    fireEvent.click(await screen.findByRole("button", { name: "Importar 2 ofertas" }));
    expect(await screen.findByText("Se han importado 2 ofertas")).toBeVisible();
    expect(screen.getByText("Las ganadas aparecerán en Contratos en un día.")).toBeInTheDocument();
    expect(screen.getByText(/con el contrato en vigor quedan a tu nombre/)).toBeInTheDocument();
    expect(screen.queryByText(/siguen en curso/)).not.toBeInTheDocument();
    const ultima = enviado().at(-1)!;
    expect(ultima).toMatchObject({ confirmar: true, resultados: { Descartada: "perdida" } });
    // Lo que se importa es lo que se vio: también la que casó sola va con su expediente.
    expect(ultima.filas.map((fila) => fila.licitacion_id)).toEqual(["EXP-A", "EXP-B", null]);

    // Lo que no entra, con las columnas de su hoja, su motivo y sin fórmulas vivas.
    pulsar("Descargar la que no entra");
    await waitFor(() => expect(guardarFichero).toHaveBeenCalledOnce());
    const [nombre, blob] = guardarFichero.mock.calls[0] as [string, Blob];
    expect(nombre).toBe("ofertas-sin-importar.csv");
    const csv = (await blob.text()).split("\n");
    expect(csv).toHaveLength(2);
    expect(csv[1]).toBe(
      `"4";"'=99/2020";"Cabildo";"01/01/2020";"Perdida";"En Outvey no hay ningún expediente «99/2020»."`,
    );
  });

  it("con varias pestañas dice cuáles se han leído, cuáles no y de cuál es cada fila", async () => {
    const libro: Schemas["HojaHistorico"] = {
      ...HOJA,
      pestanas: ["2023", "2024"],
      pestanas_sin_leer: ["Resumen"],
      filas: HOJA.filas.map((fila, i) => ({ ...fila, donde: `fila 2 de «${2022 + i}»` })),
    };
    const enviado = abrir((body) => {
      const revision = revisar(body);
      return { ...revision, filas: revision.filas.map((fila, i) => ({ ...fila, donde: body.filas[i].donde })) };
    }, libro);
    await subir();
    expect(await screen.findByText(/^Hemos leído 3 filas de las pestañas «2023» y «2024»\./)).toBeVisible();
    expect(screen.getByText(/^No hemos leído la pestaña «Resumen»\./)).toBeVisible();

    pulsar("Comprobar las ofertas");
    expect(await screen.findByText("fila 2 de «2022»")).toBeVisible();
    expect(enviado()[0].filas.map((fila) => fila.donde)).toEqual(libro.filas.map((fila) => fila.donde));
    pulsar("Descargar las 2 que no entran");
    await waitFor(() => expect(guardarFichero).toHaveBeenCalledOnce());
    expect(await (guardarFichero.mock.calls[0][1] as Blob).text()).toContain('"fila 2 de «2024»";"');
  });

  it("de un CSV no nombra pestañas que no tiene", async () => {
    abrir();
    await subir();
    expect(await screen.findByText(/^Hemos leído 3 filas\./)).toBeVisible();
    expect(screen.queryByText(/pestaña/)).not.toBeInTheDocument();
  });

  it("sin expediente ni enlace no deja seguir y dice por qué", async () => {
    abrir(revisar, { ...HOJA, columnas: {} });
    await subir();
    expect(await screen.findByLabelText("Número de expediente")).toBeInvalid();
    expect(screen.getByRole("button", { name: "Comprobar las ofertas" })).toBeDisabled();
    elegir("Enlace", "0");
    expect(screen.getByLabelText("Número de expediente")).toBeValid();
    expect(screen.getByRole("button", { name: "Comprobar las ofertas" })).toBeEnabled();
  });

  it("si la hoja no se puede leer, dice por qué y deja elegir otra", async () => {
    abrir(revisar, respuesta(422, { detail: "El fichero no es un .xlsx ni un .csv." }));
    await subir(new File(["%PDF"], "ofertas.pdf"));
    expect(await screen.findByRole("alert")).toHaveTextContent("El fichero no es un .xlsx ni un .csv.");
    expect(screen.getByRole("button", { name: /Suelta aquí la hoja/ })).toBeEnabled();
  });

  it("una importación sin respuesta no se da por hecha ni por perdida", async () => {
    abrir((body) => (body.confirmar ? respuesta(503, {}) : revisar(body)));
    await subir();
    await screen.findByLabelText("Número de expediente");
    pulsar("Comprobar las ofertas");
    fireEvent.click(await screen.findByRole("button", { name: "Importar 1 oferta" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Puedes repetirla: no se duplica nada\./);
    expect(screen.getByRole("button", { name: "Importar 1 oferta" })).toBeEnabled();
  });

  it("el resultado se lee antes de que lo importado quite el estado vacío que lleva el botón", async () => {
    const leidas = vi.fn();
    function EstadoVacio() {
      const { data } = useQuery({ queryKey: pursuitKeys.lists, queryFn: () => (leidas(), leidas.mock.calls.length) });
      return data === 1 ? <BotonImportarHistorico /> : <p>Tablero con ofertas</p>;
    }
    servir((url, _metodo, init) =>
      url.includes("/lectura") ? HOJA : revisar(JSON.parse(String(init?.body)) as Entrada),
    );
    render(<EstadoVacio />, { wrapper: conProveedores() });
    fireEvent.click(await screen.findByRole("button", { name: "Importar histórico" }));
    await subir();
    await screen.findByLabelText("Número de expediente");
    pulsar("Comprobar las ofertas");
    fireEvent.click(await screen.findByRole("button", { name: "Importar 1 oferta" }));
    await screen.findByText("Se ha importado 1 oferta");
    expect(leidas).toHaveBeenCalledOnce();
    fireEvent.click(screen.getAllByRole("button", { name: "Cerrar" })[0]);
    expect(await screen.findByText("Tablero con ofertas")).toBeInTheDocument();
  });

  it("quien solo puede leer no ve la acción", () => {
    rol.puedeEscribir = false;
    const { container } = render(<BotonImportarHistorico />, { wrapper: conProveedores() });
    expect(container).toBeEmptyDOMElement();
  });
});
