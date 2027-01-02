/**
 * La ficha de filtros de una pregunta, puesta en palabras.
 *
 * La rellena la IA y la ejecuta la API (`POST /investigador/preguntar`); aquí
 * solo se dice qué filtra y se corrige. Corregirla —quitar un filtro, ordenar,
 * abrir los contratos de una cifra— es mandar otra ficha, sin volver a la IA.
 */

import type { Schemas } from "@/lib/api-types";
import { SECTOR } from "@/lib/sectores";
import { nombreTecnologia } from "@/lib/tecnologias";
import { formatCurrency, formatNumber, formatPercent, formatVentana } from "@/lib/utils";

/** Con lo que no se pidió ausente: así viaja y así va en la dirección. */
export type Ficha = Partial<Schemas["Ficha"]>;
export type Campo = keyof Ficha;
export type SalidaFicha = Schemas["Ficha"]["salida"];
export type Aviso = Schemas["AvisoInvestigador"];
export type Contrato = Schemas["ContratoEncontrado"];

/** Todos los campos del contrato: uno nuevo no compila hasta que entra aquí. */
const TIPO: Record<Campo, "lista" | "number" | "string" | "boolean"> = {
  tecnologias: "lista",
  texto: "lista",
  cpv: "lista",
  organos: "lista",
  organos_excluir: "lista",
  empresas: "lista",
  ccaa: "lista",
  provincia: "lista",
  procedimiento: "lista",
  perfiles: "lista",
  ministerio: "string",
  sector: "string",
  situacion: "string",
  presupuesto_min: "number",
  presupuesto_max: "number",
  adjudicado_min: "number",
  adjudicado_max: "number",
  baja_min: "number",
  baja_max: "number",
  tarifa_min: "number",
  tarifa_max: "number",
  ofertas_min: "number",
  ofertas_max: "number",
  peso_precio_min: "number",
  peso_precio_max: "number",
  duracion_min: "number",
  duracion_max: "number",
  publicada_desde: "string",
  publicada_hasta: "string",
  adjudicada_desde: "string",
  adjudicada_hasta: "string",
  cierra_desde: "string",
  cierra_hasta: "string",
  vence_desde: "string",
  vence_hasta: "string",
  salida: "string",
  medida: "string",
  por_anio: "boolean",
  orden: "string",
};

const POR_DEFECTO: Ficha = { salida: "listado", medida: "contratos", por_anio: false, orden: "recientes" };

/** Solo lo que se pidió, para que la dirección y la clave de caché no carguen con vacíos. */
export function compactar(ficha: Ficha): Ficha {
  return Object.fromEntries(
    Object.entries(ficha).filter(
      ([campo, valor]) =>
        valor != null && !(Array.isArray(valor) && valor.length === 0) && valor !== POR_DEFECTO[campo as Campo],
    ),
  ) as Ficha;
}

/** La ficha de la dirección, que cualquiera puede tocar. Los valores fuera de lista los rechaza la API. */
export function leerFicha(valor: unknown): Ficha | null {
  if (!valor || typeof valor !== "object" || Array.isArray(valor)) return null;
  const validos = Object.entries(valor).filter(([campo, v]) => {
    const tipo = Object.hasOwn(TIPO, campo) ? TIPO[campo as Campo] : null;
    return tipo === "lista" ? Array.isArray(v) && v.every((x) => typeof x === "string") : typeof v === tipo;
  });
  return Object.fromEntries(validos) as Ficha;
}

const SITUACION: Record<NonNullable<Schemas["Ficha"]["situacion"]>, string> = {
  admite_ofertas: "Admiten ofertas",
  en_evaluacion: "En evaluación",
  adjudicada: "Adjudicados",
  anulada: "Anulados",
};

/** Un filtro de la ficha: qué dice, y los campos que se van con su «×». */
export interface ChipFicha {
  texto: string;
  campos: Campo[];
}

const o = (valores: readonly string[] | undefined) => (valores ?? []).join(" o ");
const conRotulo = (rotulo: string, valores: string) => (valores ? `${rotulo}: ${valores}` : null);
const euros = (n: number) => formatCurrency(n);
export const eurosHora = (n: number) =>
  `${formatNumber(n, "es-ES", { decimales: Number.isInteger(n) ? 0 : 2 })} €/hora`;
/** El límite que se escribió: «20%», no «20,0%». */
const porcentaje = (n: number) => formatPercent(n, Number.isInteger(n) ? 0 : 1);
/** «3 años», no «36 meses»; los que no son años justos, en meses. */
function duracion(meses: number): string {
  const [n, uno, varios] = meses > 0 && meses % 12 === 0 ? [meses / 12, "año", "años"] : [meses, "mes", "meses"];
  return `${formatNumber(n)} ${n === 1 ? uno : varios}`;
}
/** La API guarda el grupo sin los ceros del final: «72» es «72000000». */
const codigoCpv = (codigo: string) => codigo.padEnd(8, "0");

function rango(
  rotulo: string,
  minimo: number | null | undefined,
  maximo: number | null | undefined,
  dice: (n: number) => string,
): string | null {
  if (minimo != null && maximo != null) {
    return `${rotulo}: ${minimo === maximo ? dice(minimo) : `entre ${dice(minimo)} y ${dice(maximo)}`}`;
  }
  if (minimo != null) return `${rotulo}: desde ${dice(minimo)}`;
  return maximo != null ? `${rotulo}: hasta ${dice(maximo)}` : null;
}

function fechas(verbo: string, desde: string | null | undefined, hasta: string | null | undefined): string | null {
  const ventana = formatVentana(desde, hasta);
  return ventana && `${verbo} ${ventana}`;
}

/** La dirección puede traer cualquier texto, también `constructor`. */
const enPalabras = (mapa: Record<string, string>, valor: string) => (Object.hasOwn(mapa, valor) ? mapa[valor] : valor);

/**
 * El mínimo que deja pasar cualquier baja o importe, pero no su falta: así el
 * listado de una cifra trae los contratos que entraron en la cuenta. De más, solo
 * los avisos que agrupan contratos, que la cifra ya dice que no cuenta.
 */
const CUALQUIER_BAJA = -100;
const CUALQUIER_IMPORTE = 0.01;

/** La baja mínima que se pidió de verdad. */
export const bajaMinima = ({ baja_min }: Ficha) => (baja_min == null || baja_min === CUALQUIER_BAJA ? null : baja_min);

/** Un chip por filtro, en el orden en que se lee la pregunta. */
export function chipsDeFicha(f: Ficha, etiquetaProcedimiento: (codigo: string) => string): ChipFicha[] {
  const candidatos: [string | null | undefined, ...Campo[]][] = [
    [o(f.tecnologias?.map((t) => nombreTecnologia(t))), "tecnologias"],
    [o(f.texto?.map((t) => `«${t}»`)), "texto"],
    [conRotulo("CPV", o(f.cpv?.map(codigoCpv))), "cpv"],
    [f.ministerio && `${f.ministerio} y sus organismos`, "ministerio"],
    [f.sector && conRotulo("Sector", enPalabras(SECTOR, f.sector)), "sector"],
    [conRotulo("Organismo", o(f.organos)), "organos"],
    [conRotulo("Excepto", (f.organos_excluir ?? []).join(", ")), "organos_excluir"],
    [conRotulo("Ganados por", o(f.empresas)), "empresas"],
    // Comunidad y provincia son alternativas para la API: un solo filtro de lugar.
    [o([...(f.ccaa ?? []), ...(f.provincia ?? [])]), "ccaa", "provincia"],
    [f.situacion && enPalabras(SITUACION, f.situacion), "situacion"],
    [conRotulo("Procedimiento", o(f.procedimiento?.map(etiquetaProcedimiento))), "procedimiento"],
    [rango("Presupuesto", f.presupuesto_min, f.presupuesto_max, euros), "presupuesto_min", "presupuesto_max"],
    [
      f.adjudicado_min === CUALQUIER_IMPORTE && f.adjudicado_max == null
        ? "Con importe adjudicado"
        : rango("Adjudicado", f.adjudicado_min, f.adjudicado_max, euros),
      "adjudicado_min",
      "adjudicado_max",
    ],
    [
      f.baja_min === CUALQUIER_BAJA && f.baja_max == null
        ? "Con baja calculada"
        : rango("Baja", f.baja_min, f.baja_max, porcentaje),
      "baja_min",
      "baja_max",
    ],
    [rango("Tarifa", f.tarifa_min, f.tarifa_max, eurosHora), "tarifa_min", "tarifa_max"],
    [conRotulo("Perfil", o(f.perfiles)), "perfiles"],
    [rango("Ofertas recibidas", f.ofertas_min, f.ofertas_max, (n) => formatNumber(n)), "ofertas_min", "ofertas_max"],
    [rango("Peso del precio", f.peso_precio_min, f.peso_precio_max, porcentaje), "peso_precio_min", "peso_precio_max"],
    [rango("Duración", f.duracion_min, f.duracion_max, duracion), "duracion_min", "duracion_max"],
    [fechas("Publicados", f.publicada_desde, f.publicada_hasta), "publicada_desde", "publicada_hasta"],
    [fechas("Adjudicados", f.adjudicada_desde, f.adjudicada_hasta), "adjudicada_desde", "adjudicada_hasta"],
    [fechas("Cierran", f.cierra_desde, f.cierra_hasta), "cierra_desde", "cierra_hasta"],
    [fechas("Vencen", f.vence_desde, f.vence_hasta), "vence_desde", "vence_hasta"],
  ];
  return candidatos.flatMap(([texto, ...campos]) => (texto ? [{ texto, campos }] : []));
}

export function quitarDeFicha(ficha: Ficha, chip: ChipFicha): Ficha {
  const resto = { ...ficha };
  for (const campo of chip.campos) delete resto[campo];
  return compactar(resto);
}

/** Lo que admite un nombre de la ficha (`_Texto` de `shared/dto/investigador.py`). */
const MAX_NOMBRE = 120;

/** Los nombres se buscan por palabras completas: cortar a media palabra no encontraría nada. */
function recortar(nombre: string): string {
  const limpio = nombre.trim();
  return limpio.length <= MAX_NOMBRE ? limpio : limpio.slice(0, MAX_NOMBRE + 1).replace(/\s+\S*$/, "");
}

/** Se pregunta por la baja: los contratos con una dudosa van aparte. */
export const acotaBaja = (f: Ficha) => f.baja_min != null || f.baja_max != null;

/** Los contratos que hay detrás de una fila de ranking o de una cifra. */
export function contratosDetras(
  ficha: Ficha,
  { empresa, organo, anio }: { empresa?: string; organo?: string; anio?: number | null } = {},
): Ficha {
  const detras: Ficha = { ...ficha, salida: "listado", medida: "contratos", por_anio: false };
  if (empresa) detras.empresas = [recortar(empresa)];
  if (organo) detras.organos = [recortar(organo)];
  if (ficha.salida === "baja_media" && !acotaBaja(ficha)) detras.baja_min = CUALQUIER_BAJA;
  const deImporte = ficha.salida === "suma_adjudicado" || ficha.salida === "media_adjudicado";
  if (deImporte && ficha.adjudicado_min == null && ficha.adjudicado_max == null) {
    detras.adjudicado_min = CUALQUIER_IMPORTE;
  }
  if (ficha.salida === "media_ofertas" && ficha.ofertas_min == null && ficha.ofertas_max == null) {
    detras.ofertas_min = 1;
  }
  if (anio != null) {
    // El mismo año con el que cuenta `cifras` (db/repositories/investigador_ficha.py).
    const deLaAdjudicacion =
      deImporte ||
      ficha.salida === "baja_media" ||
      ficha.salida === "media_ofertas" ||
      Boolean(ficha.adjudicada_desde || ficha.adjudicada_hasta);
    const [desde, hasta] = deLaAdjudicacion
      ? (["adjudicada_desde", "adjudicada_hasta"] as const)
      : (["publicada_desde", "publicada_hasta"] as const);
    const [primero, ultimo] = [`${anio}-01-01`, `${anio}-12-31`];
    const [pedidoDesde, pedidoHasta] = [ficha[desde], ficha[hasta]];
    detras[desde] = pedidoDesde && pedidoDesde > primero ? pedidoDesde : primero;
    detras[hasta] = pedidoHasta && pedidoHasta < ultimo ? pedidoHasta : ultimo;
  }
  return compactar(detras);
}

const contratos = (n: number) => `${formatNumber(n)} ${n === 1 ? "contrato" : "contratos"}`;

/** «12 contratos», o qué pasa si ninguno es seguro. */
export function tituloListado(total: number, dudosos: number): string {
  if (total > 0) return contratos(total);
  return dudosos > 0 ? "Ningún contrato confirmado" : "Ningún contrato cumple todo lo que pides";
}

export function tituloRanking({ salida, medida }: Ficha): string {
  if (salida === "ranking_organos") {
    return medida === "importe" ? "Organismos que más importe han adjudicado" : "Organismos con más contratos";
  }
  return medida === "importe" ? "Empresas que más importe han ganado" : "Empresas con más contratos ganados";
}

/** Rótulo de cada cifra y cómo se escribe su valor. */
export const CIFRA: Record<
  Exclude<SalidaFicha, "listado" | "ranking_empresas" | "ranking_organos">,
  { titulo: string; dice: (n: number) => string }
> = {
  recuento: { titulo: "Número de contratos", dice: (n) => formatNumber(n) },
  suma_adjudicado: { titulo: "Importe adjudicado", dice: euros },
  suma_presupuesto: { titulo: "Presupuesto de licitación, sin IVA", dice: euros },
  baja_media: { titulo: "Baja media", dice: (n) => formatPercent(n) },
  media_adjudicado: { titulo: "Importe adjudicado medio por contrato", dice: euros },
  media_ofertas: { titulo: "Ofertas recibidas de media en cada lote", dice: (n) => formatNumber(n, "es-ES", { decimales: 1 }) },
};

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
  }
}

/** Por qué un contrato va entre los dudosos. */
export const DUDA: Record<NonNullable<Contrato["dudas"]>[number], string> = {
  tecnologia_posible: "Puede que no sea de esa tecnología",
  iva_desconocido: "No consta si el presupuesto lleva IVA",
  varias_adjudicaciones: "Hay varias adjudicaciones y se compara su suma",
};
