/**
 * Separa el arranque administrativo de un título («El objeto del contrato es la
 * contratación de…») de lo que de verdad se compra.
 *
 * No quita ni corrige nada: las dos partes juntas son el título publicado. Solo
 * reconoce fórmulas sin información; «servicio», «suministro» u «obras» dicen
 * qué tipo de compra es y se quedan siempre en la segunda parte.
 */

// Lo que puede ir entre «objeto» y su verbo: «del presente contrato», «de esta
// licitación», «principal del contrato»… Lista cerrada, para no tragarse lo que
// se compra en «El objeto del suministro de licencias Oracle es la renovación».
const PAPEL = String.raw`(?:principal|del?|la|el|est[ea]|presente|contrato|contrataci[oó]n|licitaci[oó]n|expediente|procedimiento|pliego|documento|concurso|concurrencia|acuerdo|marco|mixto|administrativo|negociado|basado|aquest|aquesta|present|contract(?:e|ació)|licitació|expedient|procediment|plec)`;
// Aquí no hay un verbo detrás que cierre la fórmula: el complemento va entero, o
// se llevaría el principio de «…objeto del contrato el concurso de proyectos». Y
// solo si después empieza lo que se compra (un artículo, un trámite o un infinitivo):
// «…del contrato menor el suministro» se quedaría partido por «menor».
const DEL_CONTRATO = String.raw`(?:del|de\s+la|de\s+est[ea])\s+(?:presente\s+)?(?:contrato|contrataci[oó]n|licitaci[oó]n|expediente|procedimiento|pliego|concurso|acuerdo\s+marco)(?:\s+(?:administrativo(?:\s+especial)?|de\s+(?:contrataci[oó]n|licitaci[oó]n)(?:\s+(?:p[uú]blica|electr[oó]nica))?))?`;
const OBJETO = [
  String.raw`(?:el\s+)?objeto\s+(?:${PAPEL}\s+)*(?:es|ser[aá]|consiste\s+en|lo\s+constituye)`,
  String.raw`(?:es|constituye)\s+(?:el\s+)?objeto\s+(?:principal\s+)?${DEL_CONTRATO}(?=\s+(?:el|la|los|las|un|una|contrataci[oó]n|prestaci[oó]n|\p{L}{2,}[aei]r)\s)`,
  String.raw`(?:el|la)\s+presente\s+\p{L}+\s+tiene\s+por\s+objeto`,
  String.raw`l['’]objecte\s+(?:${PAPEL}\s+)*(?:és|serà|consisteix\s+en)`,
  String.raw`(?:el|la)\s+present\s+\p{L}+\s+té\s+per\s+objecte`,
].join("|");
const ARTICULO = String.raw`(?:(?:el|la|los|las|els|les)\s+|l['’])?`;
const TRAMITE = String.raw`(?:contrataci[oó]n|prestaci[oó]n|contractació|prestació)\s+(?:del\s+|d['’]|de\s+(?:(?:los|las|la|un|una|les)\s+|l['’])?)`;

const FORMULA = new RegExp(String.raw`^\s*(?:(?:${OBJETO})\s+)?(?:${ARTICULO}${TRAMITE})*${ARTICULO}`, "iu");

/** Menos que esto no es un objeto: el título era todo fórmula y se deja entero. */
const MINIMO_RESTO = 8;

export function separarFormula(titulo: string): { formula: string; resto: string } {
  // Con mayúscula a mitad de frase, el artículo es parte de un nombre: «La Caixa».
  const formula = (FORMULA.exec(titulo)?.[0] ?? "").replace(/(?<=\s)(?:El|La|Los|Las|Els|Les)\s+$/, "");
  // Un artículo suelto («La Rioja…», «El Puig…») no es una fórmula.
  const soloArticulo = /^\s*(?:\p{L}{1,3}\s+|l['’])?$/iu.test(formula);
  if (soloArticulo || titulo.length - formula.length < MINIMO_RESTO) return { formula: "", resto: titulo };
  return { formula, resto: titulo.slice(formula.length) };
}
