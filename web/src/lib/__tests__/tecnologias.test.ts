import { expect, it } from "vitest";
import { nombreTecnologia } from "../tecnologias";

it.each([
  ["SALESFORCE", "Salesforce"],
  ["SAP,ORACLE", "SAP · Oracle"],
  ["CLOUD_INFRA,DATOS_IA", "Infraestructura, cloud y redes · Datos e IA"],
  // Lo que ya es un nombre, también el que lleva comas, y lo que no está en la lista.
  ["Infraestructura, cloud y redes", "Infraestructura, cloud y redes"],
  ["soporte", "soporte"],
  [null, null],
])("nombreTecnologia(%j) es %j", (codigo, nombre) => {
  expect(nombreTecnologia(codigo)).toBe(nombre);
});
