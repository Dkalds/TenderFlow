/**
 * Biblioteca de documentos de la organización (CU-45): cómo se nombra cada tipo
 * y cuándo uno de sus documentos responde a lo que pide el kit de una oferta.
 */
import type { Schemas } from "@/lib/api-types";

export type DocumentoBiblioteca = Schemas["DocumentoBibliotecaOut"];
export type TipoDocumentoBiblioteca = DocumentoBiblioteca["tipo"];

export const TIPO_BIBLIOTECA_LABELS: Record<TipoDocumentoBiblioteca, string> = {
  certificado: "Certificado",
  curriculum: "Currículum",
  memoria: "Memoria",
  solvencia: "Solvencia",
  otro: "Otro",
};

export const TIPOS_BIBLIOTECA = Object.keys(TIPO_BIBLIOTECA_LABELS) as TipoDocumentoBiblioteca[];

/** Palabras que no distinguen un documento de otro. */
const VACIAS = new Set(
  (
    "a al con de del el en la las lo los o para por que se segun su sus un una y " +
    "acreditacion acreditar acreditativo certificacion certificaciones certificado certificados copia " +
    "corriente cumplimiento curriculo curriculos curriculum curriculums cv cvs declaracion documentacion " +
    "documento documentos empresa estar iec inscripcion justificante licitador licitadora memoria modelo " +
    "norma obligaciones responsable sistema sistemas gestion tecnica tecnico une vigente vitae vitaes"
  ).split(" "),
);

/** Una sola de estas ya nombra el documento. */
const INEQUIVOCAS = new Set(["rolece", "ens", "deuc"]);

const ES_ANIO = /^(19|20)\d\d$/;

function normalizar(texto: string): string {
  return texto
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .replace(/\besquema nacional de seguridad\b/g, "ens")
    .trim();
}

function palabrasPropias(normalizado: string): Set<string> {
  return new Set(
    normalizado
      .split(" ")
      .filter((palabra) => palabra && !VACIAS.has(palabra) && !ES_ANIO.test(palabra) && !/^\d$/.test(palabra)),
  );
}

const PIDE_CURRICULUM = /\b(cvs?|curricul(o|os|um|ums|a))\b/;

function casa(pedido: string, documento: Pick<DocumentoBiblioteca, "titulo" | "tipo">): boolean {
  const a = normalizar(pedido);
  const b = normalizar(documento.titulo);
  if (!a || !b) return false;
  // Un currículum solo responde a quien pide currículos, y al revés: «jefe de
  // proyecto» nombra a la vez a una persona y un certificado.
  if (PIDE_CURRICULUM.test(a) !== (documento.tipo === "curriculum")) return false;
  if (a === b) return true;
  const deA = palabrasPropias(a);
  const deB = palabrasPropias(b);
  const [corta, larga] = deA.size <= deB.size ? [deA, deB] : [deB, deA];
  if (corta.size === 0 || ![...corta].every((palabra) => larga.has(palabra))) return false;
  const [unica] = corta;
  return corta.size >= 2 || larga.size === 1 || INEQUIVOCAS.has(unica);
}

/**
 * Los documentos de la biblioteca que responden a uno que pide el pliego, los
 * caducados al final y tres como mucho.
 *
 * Es comparación de nombres, sin IA, y peca de prudente: todas las palabras
 * propias de un nombre tienen que estar en el otro, y con una sola no basta
 * salvo que sea lo único que tienen los dos o una sigla inequívoca. Ofrecer el
 * certificado que no es cuesta más que no ofrecer ninguno, porque para eso está
 * «Añadir de la biblioteca».
 */
export function documentosQueCasan(pedido: string, documentos: readonly DocumentoBiblioteca[]): DocumentoBiblioteca[] {
  return documentos
    .filter((documento) => casa(pedido, documento))
    .sort((a, b) => Number(a.estado === "caducado") - Number(b.estado === "caducado"))
    .slice(0, 3);
}
