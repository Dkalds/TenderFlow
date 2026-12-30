/**
 * Vocabulario de «Desde tu última visita»: cómo se llama cada clase de cambio,
 * con qué icono se dibuja y de qué color va en la barra del reparto.
 *
 * Las claves son el `SubtipoAviso` de `services/avisos.py` más `pursuit`, que
 * es el movimiento del equipo (`services/novedades.py`). Los recuentos llegan
 * hechos en `por_subtipo`; aquí no se cuenta nada.
 *
 * Solo las dos clases con más cambios llevan color, de la serie sobria; las
 * demás, el cajón `cambio` y lo que el frontend aún no sepa nombrar van en el
 * gris de «Otros». Con un tono por clase, una lista de avisos parecía un
 * semáforo de diez luces.
 */

import {
  ArrowRightLeft,
  CalendarClock,
  CircleSlash,
  CircleX,
  Euro,
  FilePlus,
  Scale,
  Trophy,
  type LucideIcon,
} from "lucide-react";
import { ICONO_ENTIDAD } from "@/lib/iconos";
import { getSerieSobria, SERIE_RESTO } from "@/lib/chart-colors";

interface SubtipoNovedad {
  etiqueta: string;
  icono: LucideIcon;
}

/** Cuántas clases llevan color propio en la barra. */
const CON_COLOR = 2;

/** En el orden en que se desempatan dos clases con los mismos cambios. */
const CATALOGO: [string, SubtipoNovedad][] = [
  ["documento_nuevo", { etiqueta: "Documentos nuevos", icono: FilePlus }],
  ["plazo_ampliado", { etiqueta: "Plazos ampliados", icono: CalendarClock }],
  ["plazo_acortado", { etiqueta: "Plazos acortados", icono: CalendarClock }],
  ["importe_corregido", { etiqueta: "Importes corregidos", icono: Euro }],
  ["adjudicado", { etiqueta: "Adjudicados", icono: Trophy }],
  ["recurso", { etiqueta: "Recursos resueltos", icono: Scale }],
  ["pursuit", { etiqueta: "Oportunidades del equipo", icono: ICONO_ENTIDAD.oportunidad }],
  ["cambio", { etiqueta: "Otros cambios", icono: ArrowRightLeft }],
  ["anulado", { etiqueta: "Anulados", icono: CircleX }],
  ["desierto", { etiqueta: "Desiertos", icono: CircleSlash }],
];

const POSICION = new Map(CATALOGO.map(([clave], indice) => [clave, indice]));
const DESCONOCIDO: SubtipoNovedad = { etiqueta: "Otro aviso", icono: ArrowRightLeft };

/** Nombre e icono de una clase de cambio. */
export function estiloSubtipo(clave: string): SubtipoNovedad {
  const indice = POSICION.get(clave);
  return indice === undefined ? DESCONOCIDO : CATALOGO[indice][1];
}

export interface TramoReparto extends SubtipoNovedad {
  clave: string;
  n: number;
  /** Cambios de los tramos anteriores: dónde empieza este en la barra. */
  inicio: number;
  color: string;
}

/** ¿Tiene nombre propio? `cambio` y lo desconocido van siempre detrás y en gris. */
function esPropia(clave: string): boolean {
  return clave !== "cambio" && POSICION.has(clave);
}

/** Los tramos de la barra, de más a menos cambios y solo los que tienen alguno. */
export function repartoPorSubtipo(porSubtipo: Record<string, number> | undefined): TramoReparto[] {
  return Object.entries(porSubtipo ?? {})
    .filter(([, n]) => n > 0)
    .sort(
      ([a, nA], [b, nB]) =>
        Number(esPropia(b)) - Number(esPropia(a)) ||
        (esPropia(a) ? nB - nA : 0) ||
        (POSICION.get(a) ?? CATALOGO.length) - (POSICION.get(b) ?? CATALOGO.length),
    )
    .reduce<TramoReparto[]>((tramos, [clave, n], indice) => {
      const previo = tramos.at(-1);
      const inicio = previo ? previo.inicio + previo.n : 0;
      const color = indice < CON_COLOR && esPropia(clave) ? getSerieSobria(indice) : SERIE_RESTO;
      return [...tramos, { clave, n, inicio, color, ...estiloSubtipo(clave) }];
    }, []);
}
