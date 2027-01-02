/** Lo que dice Panorama de una tecnología, o de toda. */
import {
  comparable,
  diaLargo,
  enFrase,
  euros,
  fraseCambio,
  licitaciones,
  mesLargo,
  mil,
  pctEntero,
  POCAS,
  suma,
  variacion,
  type Ambito,
} from "./cifras";

export interface Titular {
  primera: string;
  segunda?: string;
  detalle: string;
}

/** Casi cuatro de cada diez de Madrid son suyas: sin decir qué es, Madrid parece comprar para sí. */
export const CENTRAL_DEL_ESTADO = "Junta de Contratación Centralizada";

/** El nombre de un órgano. El de la central lleva delante el de su dirección general, que no cabe. */
export const nombreOrgano = (organo: string): string =>
  organo.endsWith(CENTRAL_DEL_ESTADO) ? CENTRAL_DEL_ESTADO : organo;

const comoAntes = (v: number): string =>
  Math.abs(v) <= 1 ? "igual que un año antes" : `un ${Math.abs(v)}\u00a0% ${v > 0 ? "más" : "menos"}`;

function porMitades(porMes: readonly number[], meses: readonly string[]): string {
  const [antesA, antesB, ahoraA, ahoraB] = [0, 6, 12, 18].map((i) => suma(porMes.slice(i, i + 6)));
  const mitades = [
    { anterior: antesA, actual: ahoraA },
    { anterior: antesB, actual: ahoraB },
  ];
  if (!mitades.every(comparable)) return "";
  const [a, b] = mitades.map(({ anterior, actual }) => comoAntes(variacion(anterior, actual)));
  const mes = (i: number) => mesLargo(meses[i]);
  return `De ${mes(12)} a ${mes(17)}, ${a}. De ${mes(18)} a ${mes(23)}, ${b}.`;
}

export function titularPanorama(ambito: Ambito, todo: Ambito, meses: readonly string[]): Titular {
  const { actual, recientes_fuera: fuera } = ambito;
  const frases: string[] = [];
  if (actual >= POCAS) {
    frases.push(porMitades(ambito.por_mes, meses));
    if (ambito.grupo !== "todo") {
      const cuota = (100 * actual) / todo.actual;
      frases.push(
        `${cuota < 1 ? "No llegan a 1" : `Son ${Math.round(cuota)}`} de cada 100 licitaciones de tecnología.`,
      );
    }
  } else if (ambito.en_plazo > actual + fuera) {
    // El botón de al lado ofrece más de las que se acaban de contar: hay que decir por qué. Las dos causas,
    // porque `recientes_fuera` solo llega en fabricantes y proyectos, y en el resto no se sabe cuál es.
    frases.push(`El año llega hasta ${mesLargo(meses[23])} y solo cuenta las plataformas con los dos años completos.`);
  } else if (fuera === 0) {
    frases.push("Muy pocas para buscar una tendencia.");
  } else {
    frases.push(
      fuera === 1
        ? "Otra llegó por una plataforma que aún no tiene el año anterior completo."
        : `Otras ${mil(fuera)} llegaron por plataformas que aún no tienen el año anterior completo.`,
    );
  }
  return {
    primera: `${licitaciones(actual)} de ${enFrase(ambito)} en un año.`,
    segunda: fraseCambio(ambito),
    detalle: frases.filter(Boolean).join(" "),
  };
}

/** Cuántas de las que están en plazo cierran ya. */
export function prisa({ en_plazo: abiertas, cierran_pronto: pronto }: Ambito, tope: string | null | undefined): string {
  if (abiertas === 0) return "Ahora mismo no hay ninguna en plazo.";
  if (!tope) return "";
  let cierran = `${mil(pronto)} cierran`;
  if (pronto === 0) cierran = abiertas === 1 ? "No cierra" : "Ninguna cierra";
  else if (pronto === abiertas && abiertas > 1) cierran = "Todas cierran";
  else if (pronto === 1) cierran = "Una cierra";
  return `${cierran} antes del ${diaLargo(tope)}.`;
}

type Tramo = Ambito["tramos"][number];
const millones = (n: number): string => `${String(n / 1e6).replace(".", ",")}`;

/** El rótulo de una barra, entero o para una columna de móvil. */
export function rotuloTramo({ desde, hasta }: Tramo, breve = false): string {
  const nb = "\u00a0";
  if (desde == null) return breve ? `hasta ${hasta! / 1e3} mil` : `Menos de ${mil(hasta!)}${nb}€`;
  if (hasta == null) return breve ? `más de ${millones(desde)} M` : `Más de ${millones(desde)}${nb}M${nb}€`;
  if (hasta < 1e6) return breve ? `${desde / 1e3} a ${hasta / 1e3} mil` : `${mil(desde)} a ${mil(hasta)}`;
  if (breve || desde >= 1e6) return `${millones(desde)} a ${millones(hasta)}${nb}M${breve ? "" : `${nb}€`}`;
  return `${mil(desde)} a ${millones(hasta)}${nb}M${nb}€`;
}

export function presupuesto(ambito: Ambito, todo: Ambito): { titulo: string; nota: string; total: string } {
  const { presupuesto_tipico: tipico, presupuesto_p25: p25, presupuesto_p75: p75, tramos } = ambito;
  const veces = tipico && todo.presupuesto_tipico ? tipico / todo.presupuesto_tipico : 1;
  const frente = `que en el conjunto de la tecnología, ${euros(todo.presupuesto_tipico)}.`;
  const grandes = tramos[tramos.length - 1];
  const importe = suma(tramos.map((t) => t.importe));
  return {
    titulo: tipico == null ? "Muy pocas dicen su presupuesto" : `El presupuesto típico es de ${euros(tipico)}`,
    nota: [
      tipico == null
        ? `Con presupuesto sin IVA, ${mil(ambito.actual - ambito.sin_importe)} de ${mil(ambito.actual)}. Hacen falta ${POCAS} para dar uno típico.`
        : `Sin IVA. La mitad está entre ${euros(p25)} y ${euros(p75)}.`,
      veces > 1.2 && `Más ${frente}`,
      veces < 0.8 && `Menos ${frente}`,
    ]
      .filter(Boolean)
      .join(" "),
    total: [
      `En total, ${euros(importe)}.`,
      grandes.licitaciones > 2 &&
        `Las ${mil(grandes.licitaciones)} de más de ${millones(grandes.desde!)} millones son el ${pctEntero((100 * grandes.importe) / importe)}.`,
    ]
      .filter(Boolean)
      .join(" "),
  };
}

export function competencia(ambito: Ambito, todo: Ambito): { titulo: string; nota: string } {
  const { una_oferta_pct: una, contratos } = ambito;
  const sola = ambito.ofertas[0].baja_mediana;
  const adjudicados = ["Ninguno adjudicado", "De uno adjudicado"][contratos] ?? `De ${mil(contratos)} adjudicados`;
  let frente = "";
  if (ambito.grupo !== "todo") {
    if (una != null && todo.una_oferta_pct != null)
      frente = ` En toda la tecnología, el ${pctEntero(todo.una_oferta_pct)}.`;
  } else if (sola != null && sola < 0.05) {
    frente = " Con una sola, lo normal es que el precio no baje.";
  }
  return {
    titulo:
      una == null
        ? "Todavía no hay contratos suficientes para medir la competencia"
        : `El ${pctEntero(una)} de los contratos recibe una sola oferta`,
    nota: `${adjudicados} en los dos últimos años.${frente}`,
  };
}

const NUMEROS = ["", "", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez"];

export function quienCompra(ambito: Ambito): { titulo: string; nota: string } {
  const primero = ambito.organos_principales?.[0];
  const nombre = primero ? nombreOrgano(primero.organo) : "";
  const deCada = primero ? Math.round(ambito.actual / primero.licitaciones) : 0;
  if (ambito.grupo === "todo" && nombre === CENTRAL_DEL_ESTADO && deCada > 1) {
    return {
      titulo: `La ${nombre} publica una de cada ${NUMEROS[deCada] ?? deCada}`,
      nota: `Compra para organismos de todo el Estado. Las demás se reparten entre ${mil(ambito.organos - 1)} órganos.`,
    };
  }
  const n = ambito.organos;
  return {
    titulo: `${n === 1 ? "Un órgano compra" : `${mil(n)} órganos compran`} ${enFrase(ambito)}`,
    nota: primero ? `El que más, ${nombre}, con ${mil(primero.licitaciones)} de ${mil(ambito.actual)}.` : "",
  };
}

/** Las cinco comunidades con más, sin las que solo enseñan una parte de lo suyo. */
export function dondeSeCompra(ambito: Ambito): {
  titulo: string;
  nota: string;
  filas: { ccaa: string; actual: number }[];
} {
  const filas = (ambito.comunidades ?? []).filter((c) => !c.incompleta && c.actual > 0).slice(0, 5);
  const [a, b] = filas;
  if (!a) return { titulo: "Ninguna dice su comunidad", nota: "", filas };
  const cuota = (100 * (a.actual + (b?.actual ?? 0))) / ambito.actual;
  const parte = Math.abs(cuota - 50) < 1.5 ? "la mitad" : `el ${pctEntero(cuota)}`;
  return {
    titulo: b ? `${a.ccaa} y ${b.ccaa} publican ${parte}` : `${a.ccaa} publica ${parte}`,
    nota:
      ambito.grupo === "todo"
        ? `Las cinco primeras comunidades, el ${pctEntero((100 * suma(filas.map((c) => c.actual))) / ambito.actual)}.`
        : `De las ${mil(ambito.actual)} licitaciones de ${enFrase(ambito)}.`,
    filas,
  };
}
