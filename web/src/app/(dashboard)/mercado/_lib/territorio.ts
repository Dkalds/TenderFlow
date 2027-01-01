/** Lo que dice Territorio: qué se mira en el mapa y cómo se cuenta cada comunidad. */
import {
  enFrase,
  euros,
  fraseCambio,
  licitaciones,
  mil,
  pctEntero,
  POCAS,
  type Ambito,
  type Comunidad,
} from "./cifras";
import { CENTRAL_DEL_ESTADO, type Titular } from "./panorama";

export type Metrica = "licitaciones" | "presupuesto" | "ofertas";

export const METRICAS: readonly { clave: Metrica; rotulo: string }[] = [
  { clave: "licitaciones", rotulo: "Licitaciones" },
  { clave: "presupuesto", rotulo: "Presupuesto típico" },
  { clave: "ofertas", rotulo: "Oferta única" },
];

/** Lo que pinta el mapa de una comunidad; nulo si no se puede decir o no tiene licitaciones. Un 0 % sí se dice. */
export function valor(c: Comunidad, metrica: Metrica): number | null {
  if (c.incompleta) return null;
  if (metrica === "licitaciones") return c.actual || null;
  if (metrica === "presupuesto") return c.presupuesto_tipico ?? null;
  // Redondeado: el mapa, la leyenda y los colores hablan del mismo número.
  return c.una_oferta_pct == null ? null : Math.round(c.una_oferta_pct);
}

export const formato: Readonly<Record<Metrica, (v: number) => string>> = {
  licitaciones: mil,
  presupuesto: euros,
  ofertas: pctEntero,
};

/** Todas las comunidades del mercado con lo que tienen en este ámbito, también las que no tienen nada. */
export function comunidadesDe(ambito: Ambito, todo: Ambito): Comunidad[] {
  const suyas = new Map((ambito.comunidades ?? []).map((c) => [c.ccaa, c]));
  return (todo.comunidades ?? []).map(
    (c) =>
      suyas.get(c.ccaa) ?? {
        ccaa: c.ccaa,
        anterior: 0,
        actual: 0,
        contratos: 0,
        en_plazo: 0,
        otras_plataformas: 0,
        incompleta: c.incompleta,
      },
  );
}

export function titularTerritorio(ambito: Ambito, comunidades: readonly Comunidad[], metrica: Metrica): Titular {
  const nombre = enFrase(ambito);
  const todo = ambito.grupo === "todo";
  if (ambito.actual < POCAS) {
    return {
      primera: `${licitaciones(ambito.actual)} de ${nombre} en un año.`,
      segunda: "Muy pocas para comparar comunidades.",
      detalle: "",
    };
  }
  const orden = comunidades
    .filter((c) => valor(c, metrica) != null)
    .sort((a, b) => valor(b, metrica)! - valor(a, metrica)!);

  if (metrica === "licitaciones") {
    const [a, b] = orden;
    if (!a) return { primera: "Ninguna dice su comunidad.", detalle: "" };
    const n = a.actual + (b?.actual ?? 0);
    const cuota = (100 * n) / ambito.actual;
    const parte = Math.abs(cuota - 50) < 1.5 ? "la mitad" : `el ${pctEntero(cuota)}`;
    const central = a.organo_principal;
    return {
      primera: b ? `${a.ccaa} y ${b.ccaa} publican ${parte}.` : `${a.ccaa} publica ${parte}.`,
      detalle:
        `${mil(n)} de ${mil(ambito.actual)} licitaciones de ${nombre}.` +
        (central?.organo.endsWith(CENTRAL_DEL_ESTADO)
          ? ` De las de ${a.ccaa}, ${mil(central.licitaciones)} son de la ${CENTRAL_DEL_ESTADO}, que compra para organismos de todo el Estado.`
          : ""),
    };
  }

  const ofertas = metrica === "ofertas";
  // Dos años de contratos frente a uno de licitaciones: el doble.
  const minimo = todo ? (ofertas ? 200 : 100) : POCAS;
  const medibles = orden.filter((c) => (ofertas ? c.contratos : c.actual) >= minimo);
  const [a] = medibles;
  const z = medibles.at(-1);
  if (!a || !z) {
    return {
      primera: `Aún no hay bastantes ${ofertas ? "contratos" : "licitaciones"} por comunidad.`,
      detalle: `Con ${mil(ambito.actual)} licitaciones de ${nombre}, cada una mueve la cifra.`,
    };
  }
  const dice = (c: Comunidad) => formato[metrica](valor(c, metrica)!);
  const varias = a !== z;
  return {
    primera: ofertas
      ? `En ${a.ccaa}, el ${dice(a)} de los contratos recibe una sola oferta.`
      : `En ${a.ccaa}, el presupuesto típico es de ${dice(a)}.`,
    segunda: varias ? `En ${z.ccaa}, ${ofertas ? "el" : "de"} ${dice(z)}.` : undefined,
    detalle: `${varias ? "Entre las comunidades con" : "Es la única con"} ${minimo} ${ofertas ? "contratos adjudicados" : "licitaciones"} o más.`,
  };
}

/** Debajo del nombre de la comunidad: cuántas, y por qué no se compara si no se compara. */
export function resumenComunidad(c: Comunidad, ambito: Ambito): string {
  const todo = ambito.grupo === "todo";
  if (c.incompleta) {
    return todo
      ? `${mil(c.actual)} en la plataforma del Estado y ${mil(c.otras_plataformas)} en la suya, que aún no tiene el año anterior completo. No hay con qué comparar.`
      : "Su propia plataforma aún no tiene el año anterior completo. No hay con qué comparar.";
  }
  const de = todo ? "" : ` de ${enFrase(ambito)}`;
  if (c.actual === 0) return `Ninguna licitación${de} en un año.`;
  return `${licitaciones(c.actual)}${de} en un año. ${fraseCambio(c)}`;
}
