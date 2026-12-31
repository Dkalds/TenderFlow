import {
  duracionLegible,
  fechasPublicadas,
  UNIDADES_DURACION,
  type FechasDelExpediente,
  type Hito,
} from "@/components/ficha/ficha-fechas";
import type { EventoDeLicitacion } from "@/hooks/use-eventos-licitacion";
import { estadoLabel } from "@/lib/estados";
import { EMPTY, formatCurrency, formatFechaExpediente, formatNumber } from "@/lib/utils";

/**
 * La cronología de un expediente: las fechas que publica y lo que le ha pasado
 * después, en una sola línea de tiempo con «hoy» en su sitio.
 *
 * Funciones puras, sin React, para probarlas con un «hoy» fijo.
 */

export interface PasoHito {
  tipo: "hito";
  hito: Hito;
}
export interface PasoEvento {
  tipo: "evento";
  /** `null` si la fuente no la da: va al principio, y se dice. */
  fecha: Date | null;
  evento: EventoDeLicitacion;
}
export type Paso = PasoHito | PasoEvento;

export interface CambioLegible {
  campo: string;
  antes: string;
  despues: string;
}

const CAMPOS: Record<string, string> = {
  estado: "Estado",
  importe: "Importe",
  duracion_valor: "Duración",
  duracion_unidad: "Unidad de la duración",
  fecha_fin: "Fin",
};

/** Los valores llegan como texto («2650000.0», «PRE»): cada campo se lee en su unidad. */
function valorLegible(campo: string, valor: string | null, unidad: string | null | undefined): string {
  if (valor == null) return EMPTY;
  if (campo === "estado") return estadoLabel(valor);
  if (campo === "fecha_fin") return formatFechaExpediente(valor);
  if (campo === "duracion_unidad") return UNIDADES_DURACION[valor]?.[1] ?? valor;
  const numero = Number(valor);
  if (campo === "importe" && Number.isFinite(numero)) return formatCurrency(numero);
  // Sin unidad conocida va la cifra sola: ponerle la de hoy la cambiaría.
  if (campo === "duracion_valor" && Number.isFinite(numero)) {
    return duracionLegible(numero, unidad) ?? formatNumber(numero);
  }
  return valor;
}

export function cambioLegible(evento: EventoDeLicitacion): CambioLegible | null {
  const { campo } = evento;
  // El adjudicatario no sustituye a otro: lo cuenta el detalle.
  if (!campo || campo === "adjudicatario") return null;
  return {
    campo: CAMPOS[campo] ?? campo,
    antes: valorLegible(campo, evento.valor_antes, evento.unidad_antes),
    despues: valorLegible(campo, evento.valor_despues, evento.unidad_despues),
  };
}

/**
 * Lo que el evento cuenta de más: ni el título del expediente ni el cambio, que
 * ya van en su sitio. El cambio en crudo empieza por su columna («importe 100 → 120»).
 */
export function detalleDelEvento(evento: EventoDeLicitacion, titulo: string | null | undefined): string | null {
  const { detalle, campo } = evento;
  if (!detalle || detalle === titulo || detalle.startsWith(`${campo} `)) return null;
  return detalle;
}

/**
 * De lo más antiguo a lo que está por venir. La publicación sale en las fechas
 * y otra vez como evento: si son del mismo día se queda el evento, que explica
 * por qué una llegó después de adjudicar.
 */
export function pasosDelExpediente(
  licitacion: FechasDelExpediente,
  eventos: readonly EventoDeLicitacion[],
  ahora: Date = new Date(),
): Paso[] {
  const deEvento = (evento: EventoDeLicitacion): Paso => ({
    tipo: "evento",
    fecha: evento.fecha ? new Date(evento.fecha) : null,
    evento,
  });
  const publicaciones = eventos.filter((evento) => evento.tipo === "publicacion");
  const dia = licitacion.fecha_publicacion?.slice(0, 10);
  const repetida = publicaciones.some((evento) => evento.fecha != null && evento.fecha.slice(0, 10) === dia);
  const pasos: Paso[] = [
    ...publicaciones.map(deEvento),
    ...fechasPublicadas(licitacion, ahora)
      .filter((hito) => !(repetida && hito.clave === "publicacion"))
      .map((hito): Paso => ({ tipo: "hito", hito })),
    ...eventos.filter((evento) => evento.tipo !== "publicacion").map(deEvento),
  ];
  if (pasos.length === 0) return [];
  pasos.push({ tipo: "hito", hito: { clave: "hoy", etiqueta: "Hoy", fecha: ahora, pasado: true } });
  // `sort` es estable: a igual instante, la publicación va antes que sus cambios y todo antes que «hoy».
  return pasos.sort((a, b) => instante(a) - instante(b));
}

const instante = (paso: Paso): number => (paso.tipo === "hito" ? paso.hito.fecha : paso.fecha)?.getTime() ?? 0;
