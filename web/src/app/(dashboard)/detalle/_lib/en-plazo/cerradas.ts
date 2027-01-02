/** Las que ya no están en plazo, tal como llegan de la API. Funciones puras, sin React. */
import type { Schemas } from "@/lib/api-types";
import { estaCerrada } from "@/lib/estados";
import type { Plazo } from "@/lib/plazo-licitaciones";
import type { Licitacion } from "./columna";
import { aFila, type Fila } from "./filtros";

type FueraDePlazo = Schemas["FueraDePlazo"];

/**
 * Llegan por columnas, y cada texto una sola vez: son decenas de miles, y fila a fila
 * pesarían diez veces más. Aquí se vuelven a montar, todas o de `desde` a `hasta`.
 */
export function aLicitaciones(datos: FueraDePlazo, desde = 0, hasta = datos.id_externo.length): Licitacion[] {
  const texto = ({ valores, filas }: Schemas["ColumnaDeTextos"], i: number) => {
    const cual = filas[i];
    return cual == null ? null : valores[cual];
  };
  const lista = ({ valores, filas }: Schemas["ColumnaDeListas"], i: number) =>
    filas[i]?.map((cual) => valores[cual]) ?? null;
  const montar = (i: number): Licitacion => ({
    id_externo: datos.id_externo[i],
    expediente: datos.expediente[i] ?? datos.id_externo[i],
    titulo: datos.titulo[i],
    organo_contratacion: texto(datos.organo_contratacion, i),
    estado: texto(datos.estado, i),
    fecha_publicacion: texto(datos.fecha_publicacion, i),
    fecha_limite: texto(datos.fecha_limite, i),
    fecha_inicio: texto(datos.fecha_inicio, i),
    fecha_fin: texto(datos.fecha_fin, i),
    fecha_actualizacion_fuente: texto(datos.fecha_actualizacion_fuente, i),
    primera_extraccion: texto(datos.primera_extraccion, i),
    ccaa: texto(datos.ccaa, i),
    provincia: texto(datos.provincia, i),
    tecnologia: texto(datos.tecnologia, i),
    ml_tech_principal: texto(datos.ml_tech_principal, i),
    procedimiento: texto(datos.procedimiento, i),
    tramitacion: texto(datos.tramitacion, i),
    tipo_contrato: texto(datos.tipo_contrato, i),
    grupo_cpv: texto(datos.grupo_cpv, i),
    sistema_contratacion: texto(datos.sistema_contratacion, i) as Licitacion["sistema_contratacion"],
    ministerio: texto(datos.ministerio, i),
    sector: texto(datos.sector, i),
    origen: texto(datos.origen, i) ?? "",
    pliegos: texto(datos.pliegos, i) as Licitacion["pliegos"],
    certificaciones: lista(datos.certificaciones, i),
    importe: datos.importe[i],
    importe_con_iva: datos.importe_con_iva[i],
    valor_estimado: datos.valor_estimado[i],
    peso_precio_pct: datos.peso_precio_pct[i],
    garantia_definitiva_pct: datos.garantia_definitiva_pct[i],
    duracion_meses: datos.duracion_meses[i],
    n_lotes: datos.n_lotes[i],
    admite_prorroga: datos.admite_prorroga[i],
    fondos_ue: datos.fondos_ue[i],
    adjudicatarios: lista(datos.adjudicatarios, i),
    importe_adjudicado: datos.importe_adjudicado[i],
    baja_real_pct: datos.baja_real_pct[i],
    n_ofertas: datos.n_ofertas[i],
    pyme: datos.pyme[i],
    fecha_adjudicacion: texto(datos.fecha_adjudicacion, i),
  });
  return datos.id_externo.slice(desde, hasta).map((_, k) => montar(desde + k));
}

const POR_TROZO = 2_500;

/** Sus filas, de trozo en trozo y soltando el hilo entre medias: montadas de una vez dejan la página parada medio segundo. */
export async function filasDe(datos: FueraDePlazo): Promise<Fila[]> {
  const filas: Fila[] = [];
  for (let desde = 0; desde < datos.id_externo.length; desde += POR_TROZO) {
    // También antes del primero: leer la respuesta ya ha ocupado el hilo.
    await new Promise((seguir) => setTimeout(seguir));
    for (const lic of aLicitaciones(datos, desde, desde + POR_TROZO)) filas.push(aFila(lic));
  }
  return filas;
}

/** ¿Es de las cerradas? Ya no se le puede presentar oferta: su estado lo dice o se le ha pasado el día. */
const cerrada = ({ lic: { estado }, medidas: { cierre } }: Fila, hoy: number) =>
  estaCerrada(estado) || (cierre == null ? estado === "EV" : cierre < hoy);

/**
 * Las del plazo que se pide, cada una en un solo sitio. Mandan las que da «en plazo», que
 * traen su Score y la hora a la que cierran: lo que ya no está en plazo llega sin hora, y
 * puede traer también lo que cierra hoy o lo que se cerró hace una hora.
 */
export function delPlazo(
  plazo: Plazo,
  enPlazo: { filas: readonly Fila[]; abiertas: readonly Fila[] },
  fuera: readonly Fila[],
  hoy: number,
): readonly Fila[] {
  if (plazo === "abiertas") return enPlazo.abiertas;
  const suyas = new Set(enPlazo.filas.map(({ id }) => id));
  const demas = fuera.filter((fila) => !suyas.has(fila.id));
  if (plazo === "todas") return [...enPlazo.filas, ...demas];
  const abiertas = new Set(enPlazo.abiertas);
  return [...enPlazo.filas.filter((fila) => !abiertas.has(fila)), ...demas.filter((fila) => cerrada(fila, hoy))];
}
