/** Lo que Mi Watchlist deduce de tus reglas y de lo que traen, sin pedir nada. */

import { diaYMes } from "@/components/pursuits/pursuit-piezas";
import { nombreTecnologia } from "@/lib/tecnologias";
import { daysLeft, formatCompactCurrency, formatNumber } from "@/lib/utils";
import type { Haz, PuntoDeLuz } from "../_components/faro/faro-dibujo";
import { nombreDeRegla } from "../_hooks/use-watchlist-rules";
import { esNueva, esReciente, porPlazo, type ResultadoCombinado } from "../_hooks/watchlist-matches";
import { ccaaLabel, textoOfertas } from "../_hooks/watchlist-rule-options";
import type { ApiRule, MatchItem } from "../_hooks/watchlist-rule-types";

/** Reglas que caben en el faro: con más, sus placas no se leen. */
export const TOPE_HACES = 6;

/**
 * Lo que espera por ti: lo de esta semana, y lo apartado que ha vuelto esta semana,
 * que no has guardado ni abierto como oportunidad (lo descartado ya no llega aquí), lo
 * que antes cierra primero. Sale de lo que se sabe en el servidor, así que es lo mismo
 * en cualquier equipo.
 */
export function porMirar(
  resultados: readonly ResultadoCombinado[],
  enJuego: { has: (id: string) => boolean },
  favoritos: { has: (id: string) => boolean },
): ResultadoCombinado[] {
  return resultados
    .filter((r) => esNueva(r) || esReciente(r.deVueltaDesde))
    .filter((r) => !enJuego.has(r.id_externo) && !favoritos.has(r.id_externo))
    .sort((a, b) => porPlazo(a, b));
}

const traidasPor = <R extends ResultadoCombinado>(resultados: readonly R[], regla: ApiRule) =>
  resultados.filter((r) => r.reglas.includes(regla.id));

export const cuantasDe = (resultados: readonly ResultadoCombinado[], regla: ApiRule) =>
  traidasPor(resultados, regla).length;

/** Los nombres de las reglas que trajeron cada resultado; dos que se llaman igual («SAP») dicen también qué las separa. */
export function origenDe(reglas: readonly ApiRule[]): (fila: ResultadoCombinado) => string {
  const nombreDe = (regla: ApiRule) => nombreDeRegla(regla) ?? "Regla sin nombre";
  const nombres = new Map(
    reglas.map((regla) => {
      const nombre = nombreDe(regla);
      const repetido = reglas.some((otra) => otra.id !== regla.id && nombreDe(otra) === nombre);
      const extra = repetido && criteriosExtra(regla);
      return [regla.id, extra ? `${nombre} (${extra})` : nombre];
    }),
  );
  return (fila) => fila.reglas.flatMap((id) => nombres.get(id) ?? []).join(", ");
}

/** Lo que mueve el equipo (`pursuit`) puede no ser nada que sigas: `donde` es lo que se dice si no es todo suyo. */
export function deQuienSon(cambios: readonly { subtipo: string }[], donde = ""): string {
  const delEquipo = cambios.filter(({ subtipo }) => subtipo === "pursuit").length;
  if (delEquipo > 0 && delEquipo === cambios.length) return " de tu equipo";
  return donde && delEquipo > 0 ? `${donde} y en tu equipo` : donde;
}

/** Siempre con su fecha: no se mira más atrás de dos semanas, y «sin cambios» a secas no sería cierto. */
export function cuantosCambios(n: number, desde: string, donde = ""): string {
  const { dia, mes } = diaYMes(desde);
  const cambios = n === 0 ? "Sin cambios" : n === 1 ? "1 cambio" : `${formatNumber(n)} cambios`;
  return `${cambios}${donde} desde el ${dia} ${mes}.`;
}

/** Las que se dibujan, en su orden de siempre: si no caben todas, las encendidas con más por mirar. */
export function reglasDelFaro(reglas: readonly ApiRule[], nuevas: readonly ResultadoCombinado[]): ApiRule[] {
  if (reglas.length <= TOPE_HACES) return [...reglas];
  const delFaro = new Set(
    [...reglas]
      .sort((a, b) => Number(b.active) - Number(a.active) || cuantasDe(nuevas, b) - cuantasDe(nuevas, a))
      .slice(0, TOPE_HACES),
  );
  return reglas.filter((regla) => delFaro.has(regla));
}

/** Una licitación como punto de luz; sin fecha límite va al fondo del haz. */
export function puntoDe(
  licitacion: Pick<MatchItem, "id_externo" | "titulo" | "importe" | "fecha_limite"> &
    Partial<Pick<MatchItem, "organo_contratacion">>,
  resto: Partial<PuntoDeLuz> = {},
): PuntoDeLuz {
  const { fecha_limite: limite, importe } = licitacion;
  const dias = daysLeft(limite);
  const fecha = limite ? diaYMes(limite) : null;
  return {
    id: licitacion.id_externo,
    dias: dias ?? Infinity,
    rotulo: licitacion.organo_contratacion ?? licitacion.titulo ?? licitacion.id_externo,
    detalle: [
      fecha ? (dias === 0 ? "cierra hoy" : `${fecha.dia} ${fecha.mes}`) : "sin fecha límite",
      importe != null && formatCompactCurrency(importe),
    ]
      .filter(Boolean)
      .join(", "),
    ...resto,
  };
}

export function hazDeRegla(
  regla: ApiRule,
  {
    resultados,
    nuevas,
    foco,
    elegida,
  }: {
    resultados: readonly ResultadoCombinado[];
    nuevas: ReadonlySet<string>;
    foco: number | null;
    elegida?: string;
  },
): Haz {
  return {
    id: String(regla.id),
    luz: !regla.active ? "apagado" : foco !== null && foco !== regla.id ? "tenue" : "encendido",
    puntos: traidasPor(resultados, regla)
      // Lo que espera por ti va primero: si no cabe todo, es lo que no puede faltar.
      .sort((a, b) => Number(nuevas.has(b.id_externo)) - Number(nuevas.has(a.id_externo)) || porPlazo(a, b))
      .map((r) => puntoDe(r, { espera: nuevas.has(r.id_externo), elegido: r.id_externo === elegida })),
  };
}

/** Lo que abre la banda: si alguien vigila y si algo espera por ti (`null`, aún no se sabe). */
export function fraseDeVigilancia(reglas: readonly ApiRule[], esperan: number | null) {
  if (reglas.length === 0) return { primera: "Dinos qué vigilar.", segunda: "Nosotros avisamos." };
  if (!reglas.some((regla) => regla.active))
    return { primera: "Nadie vigila ahora.", segunda: "Enciende una regla.", espera: true };
  return {
    primera: reglas.some(teAvisa) ? "Vigilamos por ti." : "Vigila tu equipo.",
    // Sin decir «nuevas»: lo pospuesto que vuelve también espera, y no lo es.
    segunda: esperan === null ? null : esperan === 0 ? "Nada nuevo por mirar." : `${formatNumber(esperan)} por mirar.`,
    espera: Boolean(esperan),
  };
}

/** Las que comparte el equipo no avisan a quien no se ha suscrito. */
const teAvisa = ({ active, visibility, equipo }: ApiRule) =>
  active && (visibility !== "organization" || Boolean(equipo?.propia || equipo?.suscrita));

/** Qué pasa con lo que cae en una regla, dicho según lo que tengas encendido. */
export function textoDeVigilancia(reglas: readonly ApiRule[]): string {
  if (reglas.length === 0) return "Cada 4 horas miramos todas las fuentes. Si sale algo de lo tuyo, te avisamos.";
  const activas = reglas.filter((regla) => regla.active);
  if (activas.length === 0) return "Con todas en pausa no te llegan avisos ni el resumen diario.";
  const avisan = activas.filter(teAvisa);
  if (avisan.length === 0)
    return "Lo que cae en las reglas del equipo entra aquí sin avisarte. Suscríbete a la que quieras.";
  return `Cada 4 horas miramos todas las fuentes. Lo que cae en tus reglas entra aquí y ${
    avisan.some((regla) => regla.email) ? "te llega por correo" : "te avisamos en la campana"
  }.`;
}

/** Los criterios que no dice ya el nombre de la regla, en una línea. */
export function criteriosExtra(regla: Partial<ApiRule>): string {
  const nombre = nombreDeRegla(regla) ?? "";
  return [
    regla.keyword,
    nombreTecnologia(regla.tecnologia),
    ...(regla.tecnologias ?? []).map((codigo) => nombreTecnologia(codigo)),
    regla.organo,
    regla.ccaa && ccaaLabel(regla.ccaa),
    ...(regla.ccaas ?? []).map(ccaaLabel),
    regla.provincia,
    ...(regla.provincias ?? []),
    regla.min_importe != null && `desde ${formatCompactCurrency(regla.min_importe)}`,
    regla.max_importe != null && `hasta ${formatCompactCurrency(regla.max_importe)}`,
    regla.cpv && `CPV ${regla.cpv}`,
    ...(regla.cpvs ?? []).map((cpv) => `CPV ${cpv}`),
    regla.max_ofertas_esperadas != null && textoOfertas(regla.max_ofertas_esperadas),
    regla.solo_relanzadas && "Parece que vuelven a salir",
  ]
    .filter((criterio): criterio is string => Boolean(criterio) && !nombre.includes(String(criterio)))
    .join(", ");
}

/**
 * Los criterios de una regla en el formato de `?prefill=`, que es lo que abre el
 * formulario completo con ellos. `null` si no hay ninguno, o si alguno es una lista
 * («Cataluña o Valencia»): el formulario solo admite uno y se perderían los demás.
 */
export function prefillDeRegla(regla: Partial<ApiRule>): string | null {
  if ([regla.tecnologias, regla.ccaas, regla.provincias, regla.cpvs].some((lista) => lista?.length)) return null;
  const criterios = {
    q: regla.keyword,
    tecnologia: regla.tecnologia,
    cpv: regla.cpv,
    organo: regla.organo,
    ccaa: regla.ccaa,
    provincia: regla.provincia,
    procedimiento: regla.procedimiento,
    tipo_contrato: regla.tipo_contrato,
    importe_min: regla.min_importe,
    importe_max: regla.max_importe,
    plazo_min_dias: regla.plazo_min_dias,
    cierre_desde: regla.cierre_desde,
    cierre_hasta: regla.cierre_hasta,
    ofertas_max: regla.max_ofertas_esperadas,
  };
  const escritos = Object.entries(criterios).flatMap(([clave, valor]) =>
    valor == null || valor === "" ? [] : [[clave, String(valor)]],
  );
  return escritos.length ? JSON.stringify(Object.fromEntries(escritos)) : null;
}
