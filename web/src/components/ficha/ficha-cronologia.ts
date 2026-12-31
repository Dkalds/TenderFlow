import {
  duracionLegible,
  fechasPublicadas,
  type FechasDelExpediente,
  type Hito,
} from "@/components/ficha/ficha-fechas";
import type { EventoDeLicitacion } from "@/hooks/use-eventos-licitacion";
import { estadoLabel } from "@/lib/estados";
import { formatCurrency, formatFechaExpediente } from "@/lib/utils";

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
function valorLegible(campo: string, valor: string, unidad: string | null | undefined): string {
  if (campo === "estado") return estadoLabel(valor);
  if (campo === "fecha_fin") return formatFechaExpediente(valor);
  const numero = Number(valor);
  if (campo === "importe" && Number.isFinite(numero)) return formatCurrency(numero);
  if (campo === "duracion_valor" && Number.isFinite(numero)) return duracionLegible(numero, unidad) ?? valor;
  return valor;
}

export function cambioLegible(evento: EventoDeLicitacion, unidadDuracion?: string | null): CambioLegible | null {
  const { campo, valor_antes: antes, valor_despues: despues } = evento;
  if (!campo || antes == null || despues == null) return null;
  return {
    campo: CAMPOS[campo] ?? campo,
    antes: valorLegible(campo, antes, unidadDuracion),
    despues: valorLegible(campo, despues, unidadDuracion),
  };
}

/** Lo que el evento cuenta de más: ni el título del expediente ni el cambio, que ya van en su sitio. */
export function detalleDelEvento(evento: EventoDeLicitacion, titulo: string | null | undefined): string | null {
  const { detalle, campo, valor_antes: antes, valor_despues: despues } = evento;
  if (!detalle || detalle === titulo || detalle === `${campo} ${antes} → ${despues}`) return null;
  return detalle;
}

/**
 * De lo más antiguo a lo que está por venir. La publicación sale en las fechas
 * y otra vez como evento: el evento sobra si es del mismo día.
 */
export function pasosDelExpediente(
  licitacion: FechasDelExpediente,
  eventos: readonly EventoDeLicitacion[],
  ahora: Date = new Date(),
): Paso[] {
  const hitos = fechasPublicadas(licitacion, ahora);
  const diaPublicacion = licitacion.fecha_publicacion?.slice(0, 10);
  const pasos: Paso[] = hitos.map((hito) => ({ tipo: "hito", hito }));
  for (const evento of eventos) {
    if (evento.tipo === "publicacion" && evento.fecha?.slice(0, 10) === diaPublicacion) continue;
    pasos.push({ tipo: "evento", fecha: evento.fecha ? new Date(evento.fecha) : null, evento });
  }
  if (pasos.length === 0) return [];
  pasos.push({ tipo: "hito", hito: { clave: "hoy", etiqueta: "Hoy", fecha: ahora, pasado: true } });
  // `sort` es estable: a igual instante, la publicación va antes que sus cambios y todo antes que «hoy».
  return pasos.sort((a, b) => instante(a) - instante(b));
}

const instante = (paso: Paso): number => (paso.tipo === "hito" ? paso.hito.fecha : paso.fecha)?.getTime() ?? 0;
