import { expect, it } from "vitest";
import { csvDeLista } from "../csv";
import { estadoDeConsulta } from "../estado";
import { FILAS, rotulo } from "./fixtures";

const cabecera = (consulta: string) => csvDeLista([], estadoDeConsulta(consulta), rotulo);

it("exporta las columnas que se ven, en su orden, y lo que va bajo el título", () => {
  expect(cabecera("")).toBe(
    "Expediente;Título;Órgano;Tipo de contrato;Tecnología;Comunidad;Importe (€);Cierre;Score;Identificador",
  );
  expect(cabecera("cols=importe,organo")).toBe("Expediente;Título;Tipo de contrato;Importe (€);Órgano;Identificador");
});

it("agrupada, lleva la columna del grupo una sola vez", () => {
  expect(cabecera("cols=importe&grupo=ccaa")).toContain(";Importe (€);Comunidad;Identificador");
  expect(cabecera("cols=ccaa&grupo=ccaa").match(/Comunidad/g)).toHaveLength(1);
});

it("escribe los nombres que se leen, todas las tecnologías y vacío lo que no trae el dato", () => {
  const estado = estadoDeConsulta("cols=tecnologia,ccaa,cierre");
  const [, a, , , d] = csvDeLista(FILAS, estado, rotulo).split("\n");
  expect(a).toBe("a;Licitación a;Ayuntamiento de Madrid;;SAP · Oracle;Cataluña;2027-01-05 14:00;a");
  expect(d).toBe("d;Licitación d;;;;;2026-12-31 23:30;d");
});
