import { describe, expect, it } from "vitest";
import { separarFormula } from "../formula-titulo";

describe("separarFormula", () => {
  it.each([
    ["El presente contrato tiene por objeto el ", "suministro e instalación de 150 ordenadores de sobremesa"],
    ["El objeto del contrato es la contratación del ", "servicio de asistencia técnica del sistema PACS"],
    ["El objeto de este procedimiento es la ", "adquisición en modo suscripción de licencias SQL Server"],
    ["El objeto principal del contrato consiste en el ", "suministro, distribución y transporte"],
    ["El objeto del presente Pliego lo constituye la Contratación del  ", "Suministro  peces alevines"],
    ["Es objeto del contrato la prestación del ", "SUMINISTRO/RENOVACIÓN LICENCIAS OFFICE"],
    ["Constituye el objeto de este contrato ", "cubrir las necesidades del Ayuntamiento"],
    ["Constituye el objeto del contrato el ", "concurso de proyectos para la nueva biblioteca"],
    ["Es objeto principal de la presente licitación el ", "acuerdo marco de suministro de portátiles"],
    ["Es objeto del procedimiento de licitación la contratación del ", "servicio de mantenimiento de servidores"],
    ["Es objeto del contrato administrativo especial la prestación del ", "servicio de cafetería"],
    ["Es objeto del procedimiento de contratación pública el ", "suministro de portátiles"],
    ["Es objeto del expediente de contratación el ", "suministro de licencias de ofimática"],
    ["Constituye el objeto del contrato administrativo la prestación del ", "servicio de soporte a usuarios"],
    ["La presente licitación tiene por objeto la contratación del ", "servicio de gestión de Redes Sociales"],
    ["Contratación de la prestación del ", "servicio de Oficina Técnica de Coordinación Turística"],
    ["CONTRATACIÓN DE LOS ", "SERVICIOS EXTERNOS DE VALIDACIÓN"],
    ["L’objecte del contracte és la contractació d'", "una plataforma de software de comptabilitat"],
    ["El present contracte té per objecte el ", "subministrament conjunt integrat de dues càmeres"],
    ["El objeto consiste en el ", "suministro de 4 licencias para la suite de Adobe"],
    ["El objeto del presente procedimiento de licitación es el ", "suministro e instalación de un repositorio"],
    ["El objeto del contrato es ", "Las Rozas Smart City y su plataforma de datos"],
  ])("aparta «%s»", (formula, resto) => {
    expect(separarFormula(formula + resto)).toEqual({ formula, resto });
  });

  it.each([
    "Servicio de mantenimiento y soporte de las licencias SAP",
    "Suministro de Licencias de Software",
    "La Rioja: plataforma de administración electrónica",
    "Contratación mixta de suministro y servicios",
    "Objetos perdidos: aplicación de gestión",
    "El Contrato de servicios para el diseño del Hub tiene por objeto la asistencia técnica",
    "Contratación de obras",
    "El objeto del suministro de licencias Oracle para la Universidad es la renovación de soporte",
    "Es objeto del contrato mixto el suministro e instalación de equipos",
    "Es objeto del contrato menor el suministro de equipos",
    "Es objeto del contrato mixto, el suministro de equipos",
    "Es objeto del procedimiento negociado sin publicidad la contratación del servicio de soporte",
    "Es objeto del contrato administrativo de servicios el mantenimiento de equipos",
    "Es objeto del pliego de prescripciones técnicas la contratación del servicio de soporte",
    "Objeto del lote 2, renovación Oracle, es el soporte de la base de datos",
    "",
  ])("deja entero «%s»", (titulo) => {
    expect(separarFormula(titulo)).toEqual({ formula: "", resto: titulo });
  });
});
