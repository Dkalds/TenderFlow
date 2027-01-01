import { deOrgano } from "@/lib/organo";
import { formatDia, formatNumber, truncate } from "@/lib/utils";
import { SIN_ORGANO, type Cierre, type DiaDeCierres } from "./cierres";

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
  proximo: DiaDeCierres | null;
  /** El día con más cierres. */
  diaPico: number | null;
  tuyas: readonly Cierre[];
  /** Tareas y plazos del equipo que vencen hoy o ya han vencido. */
  acciones: number;
  /** Algo del equipo cierra hoy y ya no admite oferta: ni se dice que hoy no haya nada tuyo ni que todo esté hecho. */
  despachadaHoy: boolean;
  /** Lo del Radar y, con pocas licitaciones, el resto con nombre. */
  otras: readonly Cierre[];
  /** El Radar puntúa sin saber a qué se dedica la empresa: no se dice que nada encaje con ella. */
  sinPerfil: boolean;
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
/** Lo que no hay con unos filtros puestos puede estar fuera de ellos. */
const acotar = (conFiltros: boolean, texto: string) =>
  conFiltros ? `Con estos filtros, ${texto.charAt(0).toLowerCase()}${texto.slice(1)}` : texto;

function cualesDeHoy(n: number, total: number, despachadaHoy: boolean): string {
  // «Una es tuya» no contaría la que ya está presentada, que también lo es.
  if (despachadaHoy) return n === 1 ? "Te queda una." : `Te quedan ${formatNumber(n)}.`;
  if (n === total) return n === 1 ? "Es tuya." : "Son tuyas.";
  return n === 1 ? "Una es tuya." : `${formatNumber(n)} son tuyas.`;
}

function deHoy(tuyas: readonly Cierre[], { cierranHoy, despachadaHoy }: Situacion): Titular {
  const [primera] = tuyas;
  // El mercado no cuenta las republicaciones de otra y la agenda sí: puede traer más.
  const total = Math.max(cierranHoy, tuyas.length);
  return {
    lineas: [cierran(total), cualesDeHoy(tuyas.length, total, despachadaHoy)],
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

function siguienteTuya({ tuyas, hoy, despachadaHoy, conFiltros }: Situacion): Titular {
  const [primera] = tuyas;
  const juntas = tuyas.filter((t) => t.dias === primera.dias);
  const sinDecidir = juntas.every((t) => t.porDecidir);
  const varias = juntas.length > 1;
  const otras = varias ? ` y ${juntas.length === 2 ? "otra más" : `otras ${formatNumber(juntas.length - 1)}`}` : "";
  const cuando = `${varias ? "cierran" : "cierra"} el ${diaSemana(primera.dia, hoy)}${varias ? "" : aLas(primera.hora)}`;
  return {
    lineas: [despachadaHoy ? "Hoy, nada más." : "Hoy, nada tuyo.", quedan(primera.dias)],
    texto: acotar(
      conFiltros,
      `La ${de(primera)}${otras} ${cuando}${sinDecidir ? ` y ${varias ? "siguen" : "sigue"} sin Go/No-Go` : ""}.`,
    ),
    boton: { texto: primera.porDecidir ? "Decidir Go/No-Go" : "Abrir la oportunidad", href: primera.href },
    seleccion: lic(primera),
    contar: primera.id,
  };
}

/**
 * La que cierra antes, si se sabe cuál es: con otra el mismo día, llamar a una «la
 * siguiente» sería elegirla al azar. Pasada la carta no hay recuento por día: se
 * sabe solo si todas las que hay en plazo tienen nombre.
 */
function laSiguiente({ proximo, otras, enPlazo }: Situacion): Cierre | undefined {
  if (proximo ? proximo.count > 1 : otras.length < enPlazo) return undefined;
  const dia = proximo?.dia ?? Math.min(...otras.map(({ dias }) => dias));
  const deEseDia = otras.filter(({ dias }) => dias === dia);
  return deEseDia.length === 1 ? deEseDia[0] : undefined;
}

function sinNadaTuyo(situacion: Situacion): Titular {
  const { hoy, cierranHoy, proximo, otras, sinPerfil, despachadaHoy, conFiltros } = situacion;
  if (cierranHoy > 0) {
    // Lo del Radar viene por puntuación: la primera es la mejor, no la más próxima.
    const mejor = otras.find((o) => o.clase === "parati");
    const encaja = !sinPerfil && mejor?.banda !== "Descarte";
    return {
      lineas: [cierran(cierranHoy), despachadaHoy ? "Nada más tuyo." : cierranHoy === 1 ? "No es tuya." : "Nada tuyo."],
      texto: mejor
        ? acotar(
            conFiltros,
            `${encaja ? "La que más encaja contigo" : "La de más puntuación en el Radar"} es la ${de(mejor)}: cierra ${mejor.dias === 0 ? "hoy" : `el ${diaSemana(mejor.dia, hoy)}`}.`,
          )
        : `${conFiltros ? "Con estos filtros no queda nada tuyo para hoy" : "Cada curva es un día más de plazo"}. Busca en el Radar la siguiente a la que presentarte.`,
      boton: { texto: mejor ? "Verla en el Radar" : "Buscar en el Radar", href: mejor?.href ?? "/radar" },
      seleccion: mejor ? lic(mejor) : { tipo: "dia", dia: 0 },
    };
  }
  const siguiente = laSiguiente(situacion);
  if (siguiente) {
    return {
      lineas: ["Nada para hoy.", quedan(siguiente.dias)],
      texto: acotar(
        conFiltros,
        `La siguiente es la ${de(siguiente)}: cierra el ${diaSemana(siguiente.dia, hoy)}${aLas(siguiente.hora)}.`,
      ),
      boton: { texto: "Ver la licitación", href: siguiente.href },
      seleccion: lic(siguiente),
      contar: siguiente.id,
    };
  }
  const cuando =
    proximo &&
    `${proximo.count === 1 ? "El siguiente cierre es" : "Los siguientes cierres son"} el ${diaSemana(proximo.fecha, hoy)}.`;
  return {
    lineas: ["Nada para hoy.", proximo ? quedan(proximo.dia) : "Hay tiempo."],
    texto: acotar(conFiltros, cuando ?? "Ninguna licitación cierra en los próximos 30 días."),
    boton: { texto: "Buscar en el Radar", href: "/radar" },
    seleccion: proximo && { tipo: "dia", dia: proximo.dia },
  };
}

/** Nada tuyo cierra hoy, pero hay trabajo que vence: va delante, y lo próximo que cierra queda en el texto. */
function conAcciones(n: number, { texto, seleccion }: Titular, hayTuyas: boolean): Titular {
  const vencen = n === 1 ? "Vence hoy o ya ha vencido." : "Vencen hoy o ya han vencido.";
  return {
    lineas: [n === 1 ? "Hay 1 acción" : `Hay ${formatNumber(n)} acciones`, "para hoy."],
    hoyEsTuyo: true,
    texto: hayTuyas ? `${vencen} ${texto}` : vencen,
    boton: { texto: n === 1 ? "Ver la acción" : "Ver las acciones", href: "/mi-pipeline?filtro=accion_vencida" },
    seleccion,
  };
}

/** Lo que dice la pantalla y a dónde manda: una frase, un botón y la ficha con la que abre. */
export function titularDe(situacion: Situacion): Titular {
  const { enPlazo, cierranHoy, tuyas, acciones, cuentaNueva, diaPico, sinAgenda, conFiltros } = situacion;
  const deHoyTuyas = tuyas.filter((t) => t.dias === 0);
  if (deHoyTuyas.length > 0) return deHoy(deHoyTuyas, situacion);
  if (acciones > 0) {
    const sinHoy = tuyas.length > 0 ? siguienteTuya(situacion) : sinNadaTuyo(situacion);
    return conAcciones(acciones, sinHoy, tuyas.length > 0);
  }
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
