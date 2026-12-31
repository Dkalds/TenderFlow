import { deOrgano } from "@/lib/organo";
import { formatDia, formatNumber, truncate } from "@/lib/utils";
import { diaTras, SIN_ORGANO, type Cierre } from "./cierres";

/** Lo que se mira en la ficha: una licitación con nombre, todo lo de un día o los días con más cierres. */
export type Seleccion = { tipo: "lic"; id: string } | { tipo: "dia"; dia: number } | { tipo: "tramo" };

export type Accion = "reintentar" | "quitar-filtros";

export interface Titular {
  /**
   * La segunda línea lleva el color: amarillo si hay algo tuyo hoy, verde agua si no.
   * Con más de 15 letras se escribiría sobre la orilla.
   */
  lineas: [string, string?];
  hoyEsTuyo?: boolean;
  texto: string;
  boton: { texto: string; href: string } | { texto: string; accion: Accion };
  /** Lo que la ficha enseña al entrar. */
  seleccion: Seleccion | null;
  /** La licitación hasta la que el mapa cuenta los días que dice el titular. */
  contar?: string;
}

export interface Situacion {
  hoy: string;
  enPlazo: number;
  cierranHoy: number;
  /** El primer día con cierres pasado hoy, si cae dentro de la carta. */
  proximoDia: number | null;
  /** El día con más cierres. */
  diaPico: number | null;
  tuyas: readonly Cierre[];
  /** Algo del equipo cierra hoy y ya no espera nada: no se dice que hoy no haya nada tuyo. */
  despachadaHoy: boolean;
  /** Lo del Radar y, con pocas licitaciones, el resto con nombre. */
  otras: readonly Cierre[];
  /** La organización no ha abierto nunca una oportunidad. */
  cuentaNueva: boolean;
  /** No se sabe qué hay tuyo: no se afirma que no haya nada. */
  sinAgenda: boolean;
  conFiltros: boolean;
}

const quedan = (dias: number) =>
  // Con tres cifras, «Quedan» pasaría de las 15 letras.
  dias === 1 ? "Queda 1 día." : `${dias < 100 ? "Quedan" : "En"} ${formatNumber(dias)} días.`;
const cierran = (n: number) => (n === 1 ? "Hoy cierra 1." : `Hoy cierran ${formatNumber(n)}.`);
/** «viernes 8», y con el mes si no es el de hoy. */
const diaSemana = (dia: string, hoy: string) =>
  formatDia(dia, {
    weekday: "long",
    day: "numeric",
    ...(dia.slice(0, 7) !== hoy.slice(0, 7) && { month: "long" }),
  });
const aLas = (hora: string | null) => (hora ? ` a las ${hora}` : "");
/** «del Ayuntamiento de Vigo»; sin órgano publicado se la conoce por su título. */
const de = ({ organo, corto, titulo }: Cierre) =>
  organo === SIN_ORGANO ? `de «${truncate(titulo, 48)}»` : deOrgano(corto);
const lic = ({ id }: Cierre): Seleccion => ({ tipo: "lic", id });

function deHoy(tuyas: readonly Cierre[], cierranHoy: number): Titular {
  const [primera] = tuyas;
  const n = tuyas.length;
  // El mercado no cuenta las republicaciones de otra y la agenda sí: puede traer más.
  const total = Math.max(cierranHoy, n);
  const cuales =
    n === total ? (n === 1 ? "Es tuya." : "Son tuyas.") : n === 1 ? "Una es tuya." : `${formatNumber(n)} son tuyas.`;
  return {
    lineas: [cierran(total), cuales],
    hoyEsTuyo: true,
    texto: primera.porDecidir
      ? `Decide si te presentas a la ${de(primera)}: cierra hoy${aLas(primera.hora)}.`
      : primera.hora
        ? `Presenta la oferta ${de(primera)} antes de las ${primera.hora}.`
        : `Presenta hoy la oferta ${de(primera)}.`,
    boton: { texto: primera.porDecidir ? "Decidir Go/No-Go" : "Terminar la oferta", href: primera.href },
    seleccion: lic(primera),
  };
}

function siguienteTuya({ tuyas, hoy, despachadaHoy }: Situacion): Titular {
  const [primera] = tuyas;
  const juntas = tuyas.filter((t) => t.dias === primera.dias);
  const sinDecidir = juntas.every((t) => t.porDecidir);
  const varias = juntas.length > 1;
  const otras = varias ? ` y ${juntas.length === 2 ? "otra más" : `otras ${formatNumber(juntas.length - 1)}`}` : "";
  const cuando = `${varias ? "cierran" : "cierra"} el ${diaSemana(primera.dia, hoy)}${varias ? "" : aLas(primera.hora)}`;
  return {
    lineas: [despachadaHoy ? "Nada para hoy." : "Hoy, nada tuyo.", quedan(primera.dias)],
    texto: `La ${de(primera)}${otras} ${cuando}${sinDecidir ? ` y ${varias ? "siguen" : "sigue"} sin Go/No-Go` : ""}.`,
    boton: { texto: primera.porDecidir ? "Decidir Go/No-Go" : "Abrir la oportunidad", href: primera.href },
    seleccion: lic(primera),
    contar: primera.id,
  };
}

function sinNadaTuyo({ hoy, cierranHoy, proximoDia, otras, despachadaHoy }: Situacion): Titular {
  // Lo del Radar viene por puntuación: la primera es la que más encaja, no la más próxima.
  const mejor = otras.find((o) => o.clase === "parati");
  if (cierranHoy > 0) {
    return {
      lineas: [
        cierran(cierranHoy),
        despachadaHoy ? "Nada pendiente." : cierranHoy === 1 ? "No es tuya." : "Nada tuyo.",
      ],
      texto: mejor
        ? `La que más encaja contigo es la ${de(mejor)}: cierra ${mejor.dias === 0 ? "hoy" : `el ${diaSemana(mejor.dia, hoy)}`}.`
        : "Cada curva es un día más de plazo. Busca en el Radar la siguiente a la que presentarte.",
      boton: { texto: mejor ? "Verla en el Radar" : "Buscar en el Radar", href: mejor?.href ?? "/radar" },
      seleccion: mejor ? lic(mejor) : { tipo: "dia", dia: 0 },
    };
  }
  const proximas = otras.filter((o) => o.dias === (proximoDia ?? o.dias));
  const siguiente = proximas.length ? proximas.reduce((a, b) => (b.dias < a.dias ? b : a)) : undefined;
  if (siguiente) {
    return {
      lineas: ["Nada para hoy.", quedan(siguiente.dias)],
      texto: `La siguiente es la ${de(siguiente)}: cierra el ${diaSemana(siguiente.dia, hoy)}${aLas(siguiente.hora)}.`,
      boton: { texto: "Ver la licitación", href: siguiente.href },
      seleccion: lic(siguiente),
      contar: siguiente.id,
    };
  }
  const dia = proximoDia == null ? null : diaTras(hoy, proximoDia);
  return {
    lineas: ["Nada para hoy.", proximoDia == null ? "Hay tiempo." : quedan(proximoDia)],
    texto: dia
      ? `Los siguientes cierres son el ${diaSemana(dia, hoy)}.`
      : "Ninguna licitación cierra en los próximos 30 días.",
    boton: { texto: "Buscar en el Radar", href: "/radar" },
    seleccion: proximoDia == null ? null : { tipo: "dia", dia: proximoDia },
  };
}

/** Lo que dice la pantalla y a dónde manda: una frase, un botón y la ficha con la que abre. */
export function titularDe(situacion: Situacion): Titular {
  const { enPlazo, cierranHoy, tuyas, cuentaNueva, diaPico, sinAgenda, conFiltros } = situacion;
  const deHoyTuyas = tuyas.filter((t) => t.dias === 0);
  if (deHoyTuyas.length > 0) return deHoy(deHoyTuyas, cierranHoy);
  if (tuyas.length > 0) return siguienteTuya(situacion);
  const alPico: Seleccion | null = diaPico == null ? null : { tipo: "dia", dia: diaPico };
  if (enPlazo === 0) {
    return {
      lineas: conFiltros ? ["Nada en plazo.", "Filtra menos."] : ["Nada en plazo."],
      texto: conFiltros
        ? "Ninguna licitación abierta cumple los filtros que tienes puestos."
        : "Ahora mismo no hay ninguna licitación abierta.",
      boton: conFiltros
        ? { texto: "Quitar los filtros", accion: "quitar-filtros" }
        : { texto: "Ver todas las licitaciones", href: "/detalle" },
      seleccion: null,
    };
  }
  if (sinAgenda) {
    return {
      lineas: [cierranHoy > 0 ? cierran(cierranHoy) : `${formatNumber(enPlazo)} en plazo.`],
      texto: "No se pudo cargar tu agenda, así que aquí falta lo tuyo.",
      boton: { texto: "Reintentar", accion: "reintentar" },
      seleccion: alPico,
    };
  }
  if (cuentaNueva) {
    return {
      lineas: [`${formatNumber(enPlazo)} en plazo.`, "Elige una."],
      texto: "La línea amarilla es hoy. Cuanto más lejos de ella, más días quedan para presentarte.",
      boton: { texto: "Elegir en el Radar", href: "/radar" },
      seleccion: alPico,
    };
  }
  return sinNadaTuyo(situacion);
}
