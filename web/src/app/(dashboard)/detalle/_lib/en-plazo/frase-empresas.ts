/** A quién se adjudicó, en una frase: «adjudicadas a Indra o a NTT Data». Funciones puras, sin React. */
import { PALABRAS_VACIAS, type Termino } from "./terminos";

/** Un nombre reconocido y por dónde va en el texto. */
export type Visto = Termino & { inicio: number; fin: number };

/** Con más, la palabra no dice de quién se habla («grupo»), y los nombres no caben en la URL. */
const MAX_EMPRESAS = 25;
const ARTICULO = /^(?:el|la|los|las)\s+/;
/** «A la empresa Indra»: lo que va delante del nombre. */
const ANTEPUESTO = /^(?:(?:el|la|los|las|empresas?)\s+)*/;
/** «Indra Sistemas SA», cuando el nombre lleva «, S.A.». */
const FORMA_JURIDICA = /^[\s,]*s\.? ?[al]\.?(?: ?u\.?)?(?![a-z\d])/;
/** «Adjudicadas a», «adjudicadas, pero no a», «adjudicadas solo a». */
const A_QUIEN = /^(?:adjudic[a-z]+)?(?:[\s,]+(?:en|de|del|por|el|la|los|las|y|pero|no|ni|solo|solamente))*[\s,]+al?\s+/;
/** Cualquier «a» de más allá, cuando ya se ha leído lo demás: «adjudicadas de mantenimiento en Madrid, a Indra». */
const A_ALGO = /(?<=[\s,])al?\s+/g;
const Y_A_QUIEN = /^(?:\s*(,)|\s+(?:o|u|y|e|ni))(\s+al?)?\s+/;

const noNombra = (palabra: string) => PALABRAS_VACIAS.has(palabra) || /^empresas?$/.test(palabra);

/** Cuántas palabras del principio del texto son también las del nombre, sin acabar en las que no nombran a nadie. */
function comunes(palabras: readonly string[], nombre: string): number {
  // Son miles de nombres a cada tecla: casi ninguno pasa de aquí.
  if (!nombre.startsWith(palabras[0])) return 0;
  const suyas = nombre.split(/[^a-z\d]+/);
  const distinta = palabras.findIndex((palabra, i) => palabra !== suyas[i]);
  let n = distinta < 0 ? palabras.length : distinta;
  while (n > 0 && noNombra(palabras[n - 1])) n -= 1;
  return n;
}

/** Las empresas que empiezan como el texto desde ahí: las que más palabras comparten. */
function empresasEn(texto: string, donde: number, empresas: readonly Termino[]): Visto[] {
  const seguido = texto.slice(donde);
  // Primero con el artículo, que puede ser del nombre; después sin él en ninguno de los dos: «al Corte Inglés».
  for (const sinArticulo of [false, true]) {
    const delante = sinArticulo ? ANTEPUESTO.exec(seguido)![0].length : 0;
    const palabras = [...seguido.slice(delante).matchAll(/[a-z\d]+/g)];
    if (!palabras.length) return [];
    const dichas = palabras.map(([palabra]) => palabra);
    let largo = 1;
    let suyas: Termino[] = [];
    for (const empresa of empresas) {
      const n = comunes(dichas, sinArticulo ? empresa.nombre.replace(ARTICULO, "") : empresa.nombre);
      if (n < largo) continue;
      if (n > largo) suyas = [];
      largo = n;
      suyas.push(empresa);
    }
    if (!suyas.length || suyas.length > MAX_EMPRESAS) continue;
    const ultima = palabras[largo - 1];
    const dicho = delante + ultima.index + ultima[0].length;
    const forma = FORMA_JURIDICA.exec(seguido.slice(dicho))?.[0].length ?? 0;
    return suyas.map((empresa) => ({ ...empresa, inicio: donde, fin: donde + dicho + forma }));
  }
  return [];
}

/** Las de una lista que empieza ahí: «Indra, Ayesa y NTT Data». */
function lista(texto: string, donde: number, terminos: readonly Termino[], empresas: readonly Termino[]): Visto[] {
  const vistas = empresasEn(texto, donde, empresas);
  if (!vistas.length) return [];
  /** «A Indra, informática»: una palabra tras una coma puede ser otra cosa, si la lista no sigue con «y». */
  let dudosas: Visto[] = [];
  donde = vistas[0].fin;
  for (let paso = Y_A_QUIEN.exec(texto.slice(donde)); paso; paso = Y_A_QUIEN.exec(texto.slice(donde))) {
    const [todo, coma, a] = paso;
    donde += todo.length;
    // «A Indra, SAP»: tras una coma, lo que ya es otra cosa no es una empresa.
    const otraCosa = ({ d, nombre }: Termino) =>
      d !== "adjudicatario" && texto.startsWith(nombre, donde) && !/[a-z\d]/.test(texto[donde + nombre.length]);
    if (coma && terminos.some(otraCosa)) break;
    const suyas = empresasEn(texto, donde, empresas);
    if (!suyas.length) break;
    donde = suyas[0].fin;
    dudosas.push(...suyas);
    if (coma && !a && /^[a-z\d]+$/.test(texto.slice(suyas[0].inicio, donde))) continue;
    vistas.push(...dudosas);
    dudosas = [];
  }
  return vistas;
}

/**
 * Las empresas que se nombran detrás de «adjudicadas», que está en `donde` aunque ya se haya
 * tapado con su fecha. Con `lejos`, aunque haya otras cosas entre medias.
 */
export function empresasDichas(texto: string, donde: number, terminos: readonly Termino[], lejos: boolean): Visto[] {
  const empresas = terminos.filter(({ d }) => d === "adjudicatario");
  const detras = texto.slice(donde);
  const empiezan = lejos ? [...detras.matchAll(A_ALGO)] : [A_QUIEN.exec(detras)];
  /** «Adjudicadas de apoyo… a»: entre medias queda algo que no se ha entendido. */
  const deOtraCosa = lejos && !A_QUIEN.test(detras);
  for (const a of empiezan) {
    if (!a) continue;
    const inicio = donde + a.index + a[0].length;
    const suyas = lista(texto, inicio, terminos, empresas);
    // «De apoyo a la gestión tributaria»: con un artículo que no es del nombre se habla de otra cosa.
    const articulo = deOtraCosa && /^(?:la|los|las)\s+(?!empresas?\s)/.exec(texto.slice(inicio))?.[0];
    if (suyas.length && (!articulo || suyas[0].nombre.startsWith(articulo))) return suyas;
  }
  return [];
}
