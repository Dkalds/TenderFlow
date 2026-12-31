/** Los papeles que acreditan a la empresa: en qué orden se renuevan y qué se dice de ellos. */
import type { Schemas } from "@/lib/api-types";
import { formatDate, formatPartesDia } from "@/lib/utils";

export type Certificacion = Schemas["OrganizationCertification"];
export type Vigencia = Schemas["VigenciaDocumento"];

/** De estos hay uno por empresa: el nuevo sustituye al que hubiera, se llame como se llame. */
const UNO_POR_EMPRESA: ReadonlySet<Certificacion["tipo"]> = new Set([
  "corriente_aeat",
  "corriente_seguridad_social",
  "rolece",
]);

const plegar = (nombre: string) => nombre.trim().toLowerCase().replace(/\s+/g, " ");
export const mismoNombre = (uno: string, otro: string) => plegar(uno) === plegar(otro);

/** La lista con ese papel puesto: en el sitio del que renueva, o al final si es nuevo. */
export function ponerPapel(
  papeles: readonly Certificacion[],
  papel: Certificacion,
  renueva?: Pick<Certificacion, "tipo" | "nombre">,
): Certificacion[] {
  const ocupa = papeles.findIndex((otro) =>
    renueva
      ? otro.tipo === renueva.tipo && otro.nombre === renueva.nombre
      : otro.tipo === papel.tipo && (UNO_POR_EMPRESA.has(papel.tipo) || mismoNombre(otro.nombre, papel.nombre)),
  );
  return ocupa < 0 ? [...papeles, papel] : papeles.map((otro, i) => (i === ocupa ? papel : otro));
}

export function titularDePapeles(vigencias: readonly Vigencia[], antesQueUnaOferta: number): string {
  const cuantos = (estado: Vigencia["estado"]) => vigencias.filter((v) => v.estado === estado).length;
  const caducados = cuantos("caducado");
  const pronto = cuantos("caduca_pronto");
  if (!vigencias.length) return "Aquí van tus papeles";
  if (caducados) return caducados === 1 ? "Tienes un papel caducado" : `Tienes ${caducados} papeles caducados`;
  if (antesQueUnaOferta)
    return antesQueUnaOferta === 1
      ? "Un papel caduca antes que una oferta"
      : `${antesQueUnaOferta} papeles caducan antes que una oferta`;
  if (pronto) return pronto === 1 ? "Un papel caduca pronto" : `${pronto} papeles caducan pronto`;
  return "Tus papeles están al día";
}

/** Los meses que marca el eje: hoy y cada tres, hasta un año. */
export function mesesDelEje(hoy: Date): string[] {
  return [3, 6, 9, 12].map((meses) => {
    const dia = new Date(hoy.getFullYear(), hoy.getMonth() + meses, 1);
    return formatPartesDia(dia, meses === 12 ? { month: "short", year: "numeric" } : { month: "long" });
  });
}

/** Qué parte del año que viene cubre un papel, de 0 a 100. */
export function loQueLeQueda(vigencia: Vigencia): number {
  return Math.max(0, Math.min(100, ((vigencia.dias_restantes ?? 0) / 365) * 100));
}

/** El PDF de un papel. Al renovarlo quedan los dos en la biblioteca: el que vale es el que más dura. */
export function pdfDe<D extends Pick<Schemas["DocumentoBibliotecaOut"], "certificacion" | "vigente_hasta">>(
  documentos: readonly D[],
  nombre: string,
): D | undefined {
  return documentos
    .filter(({ certificacion }) => certificacion?.nombre === nombre)
    .sort((a, b) => (b.vigente_hasta ?? "").localeCompare(a.vigente_hasta ?? ""))[0];
}

export function hastaCuando({ estado, vigente_hasta: hasta }: Pick<Vigencia, "estado" | "vigente_hasta">): string {
  if (estado === "sin_caducidad") return "sin caducidad declarada";
  return `${estado === "caducado" ? "caducó el" : "hasta el"} ${formatDate(hasta)}`;
}

const NOMBRES: Partial<Record<Schemas["DocumentoBibliotecaOut"]["tipo"], [string, string]>> = {
  curriculum: ["currículum", "currículos"],
  memoria: ["memoria", "memorias"],
  solvencia: ["documento de solvencia", "documentos de solvencia"],
  otro: ["documento más", "documentos más"],
};

/** Qué más hay en la biblioteca, sin contar los certificados: esos ya salen en su fila. */
export function loDemasGuardado(documentos: readonly Pick<Schemas["DocumentoBibliotecaOut"], "tipo">[]): string | null {
  const partes = Object.entries(NOMBRES).flatMap(([tipo, [uno, varios]]) => {
    const n = documentos.filter((documento) => documento.tipo === tipo).length;
    return n ? [`${n} ${n === 1 ? uno : varios}`] : [];
  });
  return partes.length ? new Intl.ListFormat("es").format(partes) : null;
}
