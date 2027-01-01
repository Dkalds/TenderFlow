import { describe, expect, it } from "vitest";

import { MERCADO, SAP, TODA } from "../../__tests__/datos";
import { competenciaDelGrupo, conRelieve, delGrupo, encendidas, titularTecnologias } from "../tecnologias";

const llano = <T>(dicho: T): T => JSON.parse(JSON.stringify(dicho).replace(/\u00a0/g, " ")) as T;
const fabricantes = delGrupo(MERCADO, "fabricante");
const codigos = (lista: readonly { codigo: string }[]) => lista.map((a) => a.codigo);

describe("Tecnologías", () => {
  it("entre fabricantes habla del que más sube y del que más baja, y los enciende", () => {
    expect(llano(titularTecnologias(MERCADO, "fabricante", undefined))).toEqual({
      primera: "Microsoft sube un 14 %.",
      segunda: "SAP baja un 29 %.",
      detalle: "910 de las 6.678 licitaciones de un año nombran un fabricante.",
    });
    expect(encendidas(fabricantes, "fabricante", undefined)).toEqual(["MICROSOFT", "SAP"]);
  });

  it("en los otros grupos, de la que va en cabeza y de la que más sube", () => {
    expect(llano(titularTecnologias(MERCADO, "proyecto", undefined))).toMatchObject({
      primera: "Infraestructura y cloud, en cabeza.",
      segunda: "ERP genérico sube un 18 %.",
    });
    expect(encendidas(delGrupo(MERCADO, "proyecto"), "proyecto", undefined)).toEqual(["CLOUD_INFRA", "ERP"]);
    expect(titularTecnologias({ ...MERCADO, ambitos: [TODA] }, "cpv", undefined).primera).toBe(
      "Ninguna licitación en un año.",
    );
  });

  it("con una elegida habla de ella y de su puesto", () => {
    expect(llano(titularTecnologias(MERCADO, "fabricante", SAP))).toEqual({
      primera: "SAP baja un 29 %.",
      segunda: "De 192 licitaciones a 137.",
      detalle: "Puesto 3 de 4 entre los fabricantes.",
    });
    const oracle = fabricantes[1];
    expect(llano(titularTecnologias(MERCADO, "fabricante", oracle)).segunda).toBe("Casi las mismas que el anterior.");
    expect(encendidas(fabricantes, "fabricante", SAP)).toEqual(["SAP"]);
  });

  it("dibuja las que tienen volumen; las de menos de 100, solo si es la elegida y da para una curva", () => {
    const con = [...fabricantes, { ...SAP, codigo: "SALESFORCE", actual: 34 }];
    expect(codigos(conRelieve(con, "TODO"))).toEqual(["MICROSOFT", "ORACLE", "SAP"]);
    expect(codigos(conRelieve(con, "SALESFORCE"))).toContain("SALESFORCE");
    expect(codigos(conRelieve(con, "IBM"))).not.toContain("IBM");
  });

  it("compara la competencia mayor con la menor, o la elegida con el total", () => {
    expect(llano(competenciaDelGrupo(fabricantes, TODA, undefined)).titulo).toBe(
      "En Oracle, el 75 % de los contratos recibe una sola oferta. En Microsoft, el 25 %.",
    );
    expect(llano(competenciaDelGrupo(fabricantes, TODA, SAP)).titulo).toBe(
      "En SAP, el 45 % de los contratos recibe una sola oferta. En toda la tecnología, el 53 %.",
    );
    expect(competenciaDelGrupo([], TODA, undefined).titulo).toBe(
      "Cuánto compran, a qué precio y con cuánta competencia",
    );
  });
});
