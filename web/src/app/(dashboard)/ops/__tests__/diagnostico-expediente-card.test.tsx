/** Ops › Datos: qué ha pasado con un expediente concreto. */
import { describe, expect, it } from "vitest";
import { fireEvent, screen, within } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { respuesta } from "@/test/respuesta-api";
import { DiagnosticoExpedienteCard } from "../_components/calidad-datos/diagnostico-expediente-card";
import { montarOps, pedidas } from "./montar-ops";

const LIMPIO: Schemas["DiagnosticoExpediente"] = {
  id_externo: "placsp:1:EXP/1",
  titulo: "Soporte SAP",
  fuente: "placsp",
  primera_lectura_at: "2026-12-01T08:00:00+00:00",
  ultima_lectura_at: "2026-12-30T08:00:00+00:00",
  estado: "PUB",
  fecha_limite: "2027-01-15T12:00:00+00:00",
  en_plazo: true,
  copia_de: [],
  copias: [],
  documentos: [],
  ficha: null,
  tecnologias: [],
  organo: { nombre: "Ayuntamiento de Pruebas", canonico: null, en_revision: false },
  empresas_en_revision: [],
  reportes_abiertos: [],
  errores_ingesta: [],
};

function buscar(texto: string, contestar: unknown) {
  const fetchMock = montarOps(<DiagnosticoExpedienteCard />, () => contestar);
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: texto } });
  expect(fetchMock).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Buscar" }));
  return fetchMock;
}

const bloque = (rotulo: string) => within(screen.getByText(rotulo, { selector: "dt" }).parentElement!);

describe("Diagnóstico de un expediente", () => {
  it("no pide nada hasta buscar, y uno sano dice que no hay nada que mirar", async () => {
    const fetchMock = buscar("https://app.test/detalle?lic=placsp%3A1%3AEXP%2F1", LIMPIO);

    expect(await screen.findByRole("link", { name: "Soporte SAP" })).toHaveAttribute(
      "href",
      "/detalle?lic=placsp%3A1%3AEXP%2F1",
    );
    expect(pedidas(fetchMock)).toEqual(["/api/v1/admin/expedientes/placsp%3A1%3AEXP%2F1"]);
    expect(bloque("Estado y plazo").getByText("Admite ofertas hasta el 15 ene 2027")).toBeInTheDocument();
    expect(bloque("Duplicados").getByText("No es copia de otro ni tiene copias")).toBeInTheDocument();
    expect(bloque("Ficha del pliego").getByText("Aún no se ha intentado")).toBeInTheDocument();
    expect(bloque("Órgano").getByText("Sin asociar a un órgano conocido")).toBeInTheDocument();
  });

  it("cada problema se cuenta en su bloque, con el enlace a donde se decide", async () => {
    buscar("placsp:1:EXP/1", {
      ...LIMPIO,
      en_plazo: false,
      copia_de: [{ id_externo: "ted:9", titulo: "El bueno", confirmado: false }],
      copias: [{ id_externo: "pscp:3", titulo: null, confirmado: true }],
      documentos: [{ estado: "sin_texto", motivo: "PDF sin capa de texto", n: 2 }],
      ficha: {
        estado: "failed",
        motivo: "El proveedor de IA contestó en blanco",
        error: "respuesta vacía",
        intentos: 1,
        modelo: "modelo-a",
        actualizada_at: "2026-12-30T08:00:00+00:00",
      },
      tecnologias: [{ tecnologia: "SAP", senales: ["titulo", "ia_del_pliego"] }],
      organo: { nombre: "Serv. de Salud", canonico: null, en_revision: true },
      empresas_en_revision: ["Consultora Dudosa SL"],
      reportes_abiertos: [{ tipo: "importe", creado_at: "2026-12-30T08:00:00+00:00" }],
      errores_ingesta: [
        {
          id: 7,
          fuente: "placsp",
          error: "ValueError: importe ilegible",
          intentos: 5,
          ultimo_intento_at: "2026-12-30T08:00:00+00:00",
          agotado: true,
        },
        {
          id: 8,
          fuente: "placsp",
          error: "ValueError: fecha ilegible",
          intentos: 0,
          ultimo_intento_at: "2026-12-30T08:00:00+00:00",
          agotado: false,
        },
      ],
    } satisfies Schemas["DiagnosticoExpediente"]);

    await screen.findByRole("link", { name: "Soporte SAP" });
    const espera: Array<[string, RegExp, string]> = [
      // Una copia sin decidir tampoco sale en los listados.
      ["Duplicados", /sin decidir/, "#duplicados"],
      ["Duplicados", /Por eso no sale en los listados/, "/detalle?lic=ted%3A9"],
      ["Duplicados", /Tiene una copia:/, "/detalle?lic=pscp%3A3"],
      ["Documentos", /Escaneado, sin texto que leer: 2/, "/detalle?lic=placsp%3A1%3AEXP%2F1"],
      ["Ficha del pliego", /Falló: El proveedor de IA contestó en blanco/, "/detalle?lic=placsp%3A1%3AEXP%2F1"],
      ["Tecnologías", /por título o descripción, lectura del pliego con IA/, "/ops?vista=etiquetado"],
      ["Órgano", /espera decisión/, "#organos"],
      ["Empresas", /Consultora Dudosa SL/, "/competencia?vista=revision"],
      ["Datos reportados", /Importe erróneo/, "#reportes"],
      ["Errores de la ingesta", /Entrada 7 · agotada/, "/ops?vista=ejecuciones"],
      ["Errores de la ingesta", /Entrada 8 · abierta/, "/ops?vista=ejecuciones"],
      ["Errores de la ingesta", /se cierra sola si el expediente vuelve a llegar/, "/ops?vista=ejecuciones"],
    ];
    for (const [rotulo, texto, destino] of espera) {
      expect(bloque(rotulo).getByText(texto)).toBeInTheDocument();
      expect(
        bloque(rotulo)
          .getAllByRole("link")
          .map((a) => a.getAttribute("href")),
      ).toContain(destino);
    }
    expect(bloque("Estado y plazo").getByText(/Ya no admite ofertas/)).toBeInTheDocument();
    // El reintento automático no vuelve a leer un aviso suelto: no se promete.
    expect(screen.queryByText(/reintent/)).not.toBeInTheDocument();
  });

  it("uno que no existe se dice claro, sin tratarlo como un fallo", async () => {
    buscar("NO-EXISTE", respuesta(404, { detail: "No hay ningún expediente con ese identificador." }));

    expect(await screen.findByText("No hay ningún expediente con ese identificador")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("sin permiso lo dice y no enseña un expediente vacío", async () => {
    buscar("placsp:1:EXP/1", respuesta(403, { detail: "Solo administradores" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("No se pudo mirar el expediente");
    expect(screen.queryByText("Duplicados", { selector: "dt" })).not.toBeInTheDocument();
  });
});
