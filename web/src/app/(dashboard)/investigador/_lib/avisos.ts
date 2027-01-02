/** Lo que una respuesta no asegura, en palabras: lo que no mira, lo que deja fuera y lo dudoso. */

import type { Schemas } from "@/lib/api-types";
import { formatNumber } from "@/lib/utils";
import type { Aviso, Contrato, Ficha, SalidaFicha } from "./ficha";
import { contratos } from "./frases";

/** Lo que se pidió y no filtra, para detrás de «No se ha tenido en cuenta». */
const SIN_CUBRIR: Record<NonNullable<Schemas["RespuestaInvestigador"]["sin_cubrir"]>[number], string> = {
  requisitos: "lo que exige el pliego",
  ute: "si la ganadora es una UTE",
  pymes: "si son pymes",
  lotes: "cómo se divide en lotes",
  competidores: "quién compite con quién",
  cuota: "la cuota de mercado",
  mi_empresa: "qué encaja con tu empresa",
  poblacion: "el tamaño del municipio",
  prorrogas: "las prórrogas",
  modificados: "las modificaciones del contrato",
  fondos_europeos: "de dónde sale el dinero",
  subcontratacion: "la subcontratación",
  desiertas: "si quedó desierta",
  duracion: "cuánto dura el contrato",
  media: "la media que pides",
  cpv: "el código CPV",
};

/** Lo que la respuesta no mira de lo que se preguntó, o nada si lo mira todo. */
export function textoSinCubrir({ sin_cubrir = [] }: Schemas["RespuestaInvestigador"], { texto }: Ficha): string | null {
  if (sin_cubrir.length === 0) return null;
  const dichas = sin_cubrir.map((condicion) => SIN_CUBRIR[condicion]);
  const ultima = dichas.pop();
  const aviso = `No se ha tenido en cuenta ${dichas.length > 0 ? `${dichas.join(", ")} ni ` : ""}${ultima}.`;
  const porPalabras = texto?.length && (sin_cubrir.includes("requisitos") || sin_cubrir.includes("fondos_europeos"));
  return porPalabras ? `${aviso} Las palabras se buscan en el título y la descripción, no en los pliegos.` : aviso;
}

/** Lo que la respuesta no cubre, siempre con su número. */
export function textoAviso({ tipo, n, de }: Aviso, salida: SalidaFicha): string {
  const uno = n === 1;
  switch (tipo) {
    case "organismos_sin_clasificar":
      return `${contratos(n)} ${uno ? "cumple" : "cumplen"} lo demás, pero su organismo está sin clasificar.`;
    case "tecnologia_posible":
      return `No se ${uno ? "cuenta" : "cuentan"} ${contratos(n)} que quizá no ${uno ? "es" : "son"} de esa tecnología.`;
    case "baja_no_calculable":
      return `${contratos(n)} no ${uno ? "publica" : "publican"} lo necesario para calcular su baja.`;
    case "baja_dudosa":
      return `No se ${uno ? "cuenta" : "cuentan"} ${contratos(n)} con una baja dudosa.`;
    case "avisos_agregados":
      return `No se ${uno ? "cuenta 1 aviso que agrupa" : `cuentan ${formatNumber(n)} avisos que agrupan`} contratos ya formalizados.`;
    case "pliegos_leidos":
      return `Hemos leído ${formatNumber(de)} pliegos; ${formatNumber(n)} ${uno ? "trae" : "traen"} precio por hora.`;
    case "posibles_repetidos":
      return salida === "listado"
        ? `No se ${uno ? "enseña" : "enseñan"} ${contratos(n)} que ${uno ? "puede" : "pueden"} estar ${uno ? "repetido" : "repetidos"}.`
        : `${contratos(n)} ${uno ? "puede" : "pueden"} estar ${uno ? "contado" : "contados"} dos veces.`;
    case "sin_fecha":
      return `${contratos(n)} sin fecha no ${uno ? "sale" : "salen"} en ningún año.`;
    case "presupuesto_no_declarado":
      return `${contratos(n)} no ${uno ? "declara" : "declaran"} su presupuesto sin IVA y no ${uno ? "suma" : "suman"}.`;
    case "duracion_desconocida":
      return `${contratos(n)} ${uno ? "cumple" : "cumplen"} lo demás, pero no ${uno ? "publica" : "publican"} cuánto ${uno ? "dura" : "duran"}.`;
    case "pyme_desconocida":
      return `${contratos(n)} ${uno ? "cumple" : "cumplen"} lo demás, pero no ${uno ? "publica" : "publican"} si lo ganó una pyme.`;
    case "desierta_desconocida":
      return `${contratos(n)} ${uno ? "cumple" : "cumplen"} lo demás, pero no consta si ${uno ? "quedó desierto" : "quedaron desiertos"}.`;
    case "desierta_en_parte":
      return `No se ${uno ? "cuenta" : "cuentan"} ${contratos(n)} con algún lote desierto y otro adjudicado o sin resolver.`;
  }
}

/** Por qué un contrato va entre los dudosos. */
export const DUDA: Record<NonNullable<Contrato["dudas"]>[number], string> = {
  tecnologia_posible: "Puede que no sea de esa tecnología",
  iva_desconocido: "No consta si el presupuesto lleva IVA",
  varias_adjudicaciones: "Hay varias adjudicaciones y se compara su suma",
};
