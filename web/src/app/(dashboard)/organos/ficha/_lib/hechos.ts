import type { FichaOrgano } from "@/hooks/use-organos";
import { daysLeft } from "@/lib/utils";

import { DIAS } from "../../_lib/meses";

export type TipoHecho = "plazo" | "vencimiento";

/** Algo con fecha en el órgano: una licitación que cierra o un contrato que vence. */
export interface Hecho {
  clave: string;
  tipo: TipoHecho;
  licitacionId: string;
  titulo: string;
  organo: string;
  fecha: string;
  dias: number;
  /** `varios` cuando cada adjudicatario tiene el suyo: la suma la tendría que dar la API (ADR-014). */
  importe: number | "varios" | null;
  /** Quien tiene el contrato, y cuántos adjudicatarios más hay. */
  empresa: string | null;
  empresaId: number | null;
  otras: number;
  /** La fecha de fin sale de la duración del contrato: no está publicada. */
  estimada: boolean;
}

/** Los plazos y los vencimientos de la ficha en una sola lista, de lo más próximo a lo más lejano. */
export function hechosDe({ plazos, vencimientos }: FichaOrgano): Hecho[] {
  const deCierre = plazos.map((plazo): Hecho => ({
    clave: `plazo-${plazo.licitacion_id}`,
    tipo: "plazo",
    licitacionId: plazo.licitacion_id,
    titulo: plazo.titulo,
    organo: plazo.organo,
    fecha: plazo.fecha,
    dias: daysLeft(plazo.fecha) ?? 0,
    importe: plazo.importe,
    empresa: null,
    empresaId: null,
    otras: 0,
    estimada: false,
  }));
  const delFinal = new Map<string, Hecho>();
  const contadas = new Set<string>();
  for (const fila of vencimientos.items ?? []) {
    const importe = fila.importe_adjudicado ?? null;
    // La API da una fila por adjudicación: en un contrato por lotes, la misma empresa puede tener varias.
    const contrato = delFinal.get(fila.licitacion_id);
    const suya = `${fila.licitacion_id} ${fila.empresa_id ?? fila.empresa}`;
    const nueva = !contadas.has(suya);
    contadas.add(suya);
    if (contrato) {
      if (nueva) contrato.otras += 1;
      // El mismo importe es el del contrato entre socias de una UTE; repetido en una empresa, el de dos lotes.
      // shortcut: dos empresas con lotes del mismo importe pasan por UTE; hasta que la API dé el lote.
      if (contrato.importe !== importe || (!nueva && importe !== null)) contrato.importe = "varios";
      continue;
    }
    delFinal.set(fila.licitacion_id, {
      clave: `vencimiento-${fila.licitacion_id}`,
      tipo: "vencimiento",
      licitacionId: fila.licitacion_id,
      titulo: fila.titulo ?? fila.licitacion_id,
      organo: fila.organo ?? "",
      fecha: fila.fecha_fin,
      dias: daysLeft(fila.fecha_fin) ?? 0,
      importe,
      empresa: fila.empresa ?? null,
      empresaId: fila.empresa_id ?? null,
      otras: 0,
      estimada: fila.fecha_fin_origen !== "real",
    });
  }
  // El orden es estable: el mismo día, los plazos van delante.
  return [...deCierre, ...delFinal.values()].sort((a, b) => a.dias - b.dias);
}

/** Grosor de una marca, separación entre dos y aire bajo la primera, en píxeles. */
export const GROSOR = 11;
const SEPARACION = 15;
const SUELO = 10;

/** Una marca de la línea: un hecho, o todos los de su tipo y su columna cuando van agrupados. */
export interface Marca {
  hechos: Hecho[];
  tipo: TipoHecho;
  /** Centro, en porcentaje del ancho. */
  x: number;
  /** De dónde a dónde va en vertical, en píxeles; iguales si es un punto. */
  desde: number;
  hasta: number;
}

/**
 * Reparte los hechos en columnas de días y los apila. Si la columna más alta no cabe
 * punto a punto, cada columna pasa a ser una barra por tipo, con el alto en proporción
 * a cuántos junta: en un órgano grande vencen cientos.
 */
export function marcasDe(
  hechos: readonly Hecho[],
  { diasPorColumna, alto }: { diasPorColumna: number; alto: number },
): { marcas: Marca[]; agrupadas: boolean } {
  const ultima = Math.floor((DIAS - 1) / diasPorColumna);
  const columnas = new Map<number, Hecho[]>();
  for (const hecho of hechos) {
    if (hecho.dias < 0 || hecho.dias > DIAS) continue;
    const columna = Math.min(Math.floor(hecho.dias / diasPorColumna), ultima);
    columnas.set(columna, [...(columnas.get(columna) ?? []), hecho]);
  }
  const base = alto - SUELO;
  const mayor = Math.max(0, ...[...columnas.values()].map((suyos) => suyos.length));
  const agrupadas = base - (mayor - 1) * SEPARACION < GROSOR / 2;
  // El hueco entre las dos barras de una columna sale del alto disponible.
  const porHecho = (base - GROSOR / 2 - SEPARACION) / mayor;

  const marcas = [...columnas].flatMap(([columna, suyos]) => {
    const x = (Math.min(columna * diasPorColumna + diasPorColumna / 2, DIAS) / DIAS) * 100;
    if (!agrupadas) {
      return suyos.map((hecho, i): Marca => {
        const y = base - i * SEPARACION;
        return { hechos: [hecho], tipo: hecho.tipo, x, desde: y, hasta: y };
      });
    }
    let desde = base;
    return (["plazo", "vencimiento"] as const).flatMap((tipo): Marca[] => {
      const delTipo = suyos.filter((hecho) => hecho.tipo === tipo);
      if (delTipo.length === 0) return [];
      const marca = { hechos: delTipo, tipo, x, desde, hasta: desde - Math.max(0, delTipo.length * porHecho - GROSOR) };
      desde = marca.hasta - SEPARACION;
      return [marca];
    });
  });
  return { marcas, agrupadas };
}
