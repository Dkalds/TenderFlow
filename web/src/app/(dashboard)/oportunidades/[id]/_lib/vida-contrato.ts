/**
 * La vida del contrato: del anuncio a su último año.
 *
 * Las fechas son las publicadas, y la adjudicación sin publicar va como
 * intervalo. Los años salen de la duración del anuncio; sin ella no se dibujan.
 */
import { duracionLegible, mesesDeEjecucion } from "@/components/ficha/ficha-fechas";
import { plazoVisual } from "@/components/pursuits/pursuit-presenters";
import { faltaPresentar, type Pursuit } from "@/hooks/use-pursuits";
import type { LicitacionDetail } from "@/lib/licitacion-detail";
import { fechaCorta } from "@/lib/adjudicacion-prevista";
import { diaISO, formatMonth } from "@/lib/utils";
import { suave } from "../../_lib/rio";
import { diaCorto } from "./fases-ficha";
import { cuantos, type Frase } from "./frase-fase";
import { HILO, LIENZO, perfilDe, type Perfil } from "./rio-ficha";

export type ContratoPublicado = Pick<
  LicitacionDetail,
  "fecha_publicacion" | "fecha_limite" | "fecha_inicio" | "fecha_fin"
> &
  Partial<Pick<LicitacionDetail, "duracion_valor" | "duracion_unidad" | "lotes">>;

type Oportunidad = Pick<Pursuit, "status" | "tender_deadline" | "expected_award" | "adjudicacion" | "lote_numero"> &
  Partial<Pick<Pursuit, "admite_empresas">>;

export interface Hito {
  clave: "publicada" | "hoy" | "cierre" | "adjudicacion" | "inicio";
  /** `AAAA-MM-DD`: el orden en el río. */
  dia: string;
  /** Su fecha, como se escribe. */
  fecha: string;
  que: string;
}

/** Un año de contrato o, si no caben de uno en uno, varios. */
export interface Tramo {
  titulo: string;
  detalle: string | null;
  anos: number;
  /** Hoy se está en él. */
  hoy: boolean;
}

export interface Vida {
  hitos: Hito[];
  tramos: Tramo[];
  /** Lo que dura, o `null` si no se ha publicado. */
  anos: number | null;
  duracion: string | null;
}

/** Más años no caben con su rótulo. */
const MAX_TRAMOS = 6;
const MESES: Record<string, number> = { ANN: 12, MON: 1, DAY: 12 / 365 };

const diaDe = (iso: string) => (iso.length > 10 ? diaISO(new Date(iso)) : iso);

/** Con el año solo si no es el de hoy: un contrato cruza varios. */
function fechaDe(iso: string, hoy: string): string {
  const dia = diaDe(iso);
  return dia.slice(0, 4) === hoy.slice(0, 4) ? diaCorto(dia) : fechaCorta(dia);
}

function adjudicacionDe({ adjudicacion, expected_award: prevista }: Oportunidad, hoy: string): Hito | null {
  const publicada = adjudicacion?.fecha_adjudicacion;
  if (publicada) {
    return { clave: "adjudicacion", dia: diaDe(publicada), fecha: fechaDe(publicada, hoy), que: "Se adjudicó" };
  }
  if (!prevista) return null;
  const dia = diaDe(prevista.fecha);
  if (prevista.metodo === "hito") {
    return { clave: "adjudicacion", dia, fecha: fechaDe(prevista.fecha, hoy), que: "Se adjudica" };
  }
  const [desde, hasta] = [prevista.p25.slice(0, 7), prevista.p75.slice(0, 7)];
  const mismoAno = desde.slice(0, 4) === hasta.slice(0, 4);
  const fecha =
    desde === hasta ? formatMonth(hasta, true) : `${formatMonth(desde, !mismoAno)} a ${formatMonth(hasta, true)}`;
  return { clave: "adjudicacion", dia, fecha, que: "Adjudicación estimada" };
}

function mesesDe(l: ContratoPublicado): number | null {
  const unidad = l.duracion_unidad ? MESES[l.duracion_unidad] : undefined;
  if (l.duracion_valor && l.duracion_valor > 0 && unidad) {
    const meses = l.duracion_valor * unidad;
    // Con un bisiesto por medio, «1461 días» son cuatro años y no cuatro y un día.
    return meses > 12 ? Math.round(meses) : meses;
  }
  return mesesDeEjecucion(l.fecha_inicio, l.fecha_fin);
}

function tramosDe(meses: number, duracion: string, acaba: string | null, enElAno: number | null): Tramo[] {
  const anos = meses / 12;
  if (anos <= 1) return [{ titulo: duracion, detalle: acaba, anos, hoy: enElAno != null && enElAno < anos }];
  const paso = Math.ceil(anos / MAX_TRAMOS);
  const total = Math.ceil(anos / paso);
  return Array.from({ length: total }, (_, i) => {
    const desde = i * paso;
    const hasta = Math.min(desde + paso, anos);
    const suyos = Math.ceil(hasta);
    // El último año puede quedarse a medias.
    const sueltos = Math.round((hasta - Math.floor(hasta)) * 12);
    const parcial = paso === 1 && sueltos > 0 && sueltos < 12 ? cuantos(sueltos, "mes", "meses") : null;
    const hoy = enElAno != null && enElAno >= desde && enElAno < hasta;
    const detalle = [hoy ? "Hoy" : null, parcial, i === total - 1 ? acaba : null].filter(Boolean).join(", ");
    return {
      titulo: suyos > desde + 1 ? `Años ${desde + 1} a ${suyos}` : `Año ${desde + 1}`,
      detalle: detalle || null,
      anos: hasta - desde,
      hoy,
    };
  });
}

const MS_ANO = 365.25 * 86_400_000;

export function vidaDe({
  licitacion: l,
  pursuit,
  ahora = Date.now(),
}: {
  licitacion: ContratoPublicado;
  pursuit: Oportunidad;
  ahora?: number;
}): Vida {
  const hoy = diaISO(ahora);
  // En un sistema dinámico vivo, la fecha del anuncio era la de su primera fase: no ha cerrado.
  const cierre = pursuit.tender_deadline ?? (pursuit.admite_empresas ? null : l.fecha_limite);
  const inicio = l.fecha_inicio ? diaDe(l.fecha_inicio) : null;
  // El inicio publicado es un plan: sin adjudicar, su fecha pasa y no ha empezado nada.
  const adjudicado = pursuit.status === "won" || pursuit.adjudicacion?.fecha_adjudicacion != null;
  const enMarcha = inicio != null && inicio <= hoy && adjudicado;

  const meses = mesesDe(l);
  const duracion =
    duracionLegible(l.duracion_valor, l.duracion_unidad) ?? (meses == null ? null : cuantos(meses, "mes", "meses"));
  const enElAno = enMarcha ? (Date.parse(hoy) - Date.parse(inicio)) / MS_ANO : null;
  const tramos =
    meses == null || duracion == null
      ? []
      : tramosDe(meses, duracion, l.fecha_fin ? `Acaba el ${fechaDe(l.fecha_fin, hoy)}` : null, enElAno);

  const hito = (clave: Hito["clave"], iso: string | null, que: string): Hito[] =>
    iso ? [{ clave, dia: diaDe(iso), fecha: fechaDe(iso, hoy), que }] : [];
  const adjudicacion = adjudicacionDe(pursuit, hoy);
  const hitos = [
    ...hito("publicada", l.fecha_publicacion, "Publicada"),
    ...hito("cierre", cierre, plazoVisual(cierre, ahora)?.banda === "pasado" ? "Cerró" : "Cierra"),
    ...(adjudicacion ? [adjudicacion] : []),
    ...hito("inicio", inicio, enMarcha ? "Empezó" : inicio && inicio < hoy ? "Empezaba" : "Empieza"),
    // Con el contrato en marcha, hoy cae dentro de uno de sus años.
    ...(tramos.some((tramo) => tramo.hoy) ? [] : hito("hoy", hoy, "Hoy")),
  ].toSorted((a, b) => a.dia.localeCompare(b.dia));

  return { hitos, tramos, anos: meses == null ? null : meses / 12, duracion };
}

/** El borde del lienzo que queda a cada lado. */
const MARGEN = 24;
/** Lo que se estrecha el río al acabar el contrato. */
const SALIDA = 26;

export interface Sitios {
  /** El centro de cada hito. */
  hitos: number[];
  tramos: { desde: number; hasta: number }[];
}

/**
 * Reparte el ancho: los hitos, a pasos iguales; el contrato, al menos la mitad y
 * según lo que dura cada tramo. En tableta (`apretado`) las fechas no caben así,
 * y el contrato se queda con lo justo para nombrar sus años.
 */
export function sitiosDe({ hitos, tramos }: Vida, apretado = false): Sitios {
  const holgado = Math.max(hitos.length, tramos.length * 1.2);
  const contrato = tramos.length === 0 ? 0 : apretado ? Math.max(2, tramos.length * 0.65) : holgado;
  const paso = (LIENZO.ancho - 2 * MARGEN - (contrato ? SALIDA : 0)) / (hitos.length + contrato);
  const total = tramos.reduce((suma, { anos }) => suma + anos, 0);
  const empieza = MARGEN + hitos.length * paso;
  const en = (anos: number) => empieza + (contrato * paso * anos) / total;
  return {
    hitos: hitos.map((_, i) => MARGEN + (i + 0.5) * paso),
    tramos: tramos.map(({ anos }, i) => {
      const antes = tramos.slice(0, i).reduce((suma, tramo) => suma + tramo.anos, 0);
      return { desde: en(antes), hasta: en(antes + anos) };
    }),
  };
}

/** Hasta que empieza es un arroyo; el contrato es el río ancho, y al acabar vuelve a serlo. */
export function perfilDeVida({ tramos }: Sitios): Perfil {
  const primero = tramos.at(0);
  const ultimo = tramos.at(-1);
  if (!primero || !ultimo) return perfilDe(() => HILO + 2);
  return perfilDe(
    (x) =>
      HILO +
      2 +
      26 * suave(primero.desde - 34, primero.desde + 4, x) -
      26 * suave(ultimo.hasta, ultimo.hasta + SALIDA + 4, x),
  );
}

/**
 * Cuánto dura y, debajo, en cuántos lotes va o cuándo empieza. De las prórrogas
 * no dice nada: muchos anuncios escriben ahí «no se contemplan» o «ver el PCAP»,
 * así que tener texto no es tener prórroga.
 */
export function fraseDeVida(vida: Vida, licitacion: ContratoPublicado, pursuit: Oportunidad): Frase {
  const lotes = licitacion.lotes?.length ?? 0;
  const inicio = vida.hitos.find(({ clave }) => clave === "inicio");
  const delInicio = inicio ? `${inicio.que} el ${inicio.fecha}.` : null;
  return {
    primera: vida.duracion ? `${vida.duracion} de contrato.` : "No dice cuánto dura.",
    segunda: pursuit.lote_numero
      ? `Solo el lote ${pursuit.lote_numero}.`
      : lotes > 1
        ? `Repartido en ${lotes} lotes.`
        : delInicio,
    espera: false,
  };
}

/** De dónde sale la fecha de adjudicación, y si el inicio publicado no la espera. */
export function sobreLaAdjudicacion({ hitos }: Vida, pursuit: Oportunidad): string | null {
  const prevista = pursuit.expected_award;
  if (!prevista || !hitos.some(({ que }) => que === "Adjudicación estimada")) return null;
  const inicio = hitos.find(({ clave }) => clave === "inicio");
  if (inicio && inicio.dia < prevista.p25 && faltaPresentar(pursuit.status)) {
    return `El anuncio pone el inicio el ${inicio.fecha}, antes de lo que este órgano suele tardar en adjudicar.`;
  }
  return `La adjudicación se estima con ${cuantos(prevista.n, "anterior", "anteriores")} de este órgano.`;
}
