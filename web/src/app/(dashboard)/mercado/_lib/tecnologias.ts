/** Lo que dice Tecnologías: qué sube, qué baja y dónde hay más competencia. */
import {
  comparable,
  corto,
  enFrase,
  fraseCambio,
  licitaciones,
  mil,
  pctEntero,
  POCAS,
  variacion,
  type Ambito,
  type Mercado,
} from "./cifras";
import type { Titular } from "./panorama";

export type Grupo = Exclude<Ambito["grupo"], "todo">;

export const GRUPOS: readonly { clave: Grupo; rotulo: string; columna: string }[] = [
  { clave: "fabricante", rotulo: "Fabricantes", columna: "Fabricante" },
  { clave: "proyecto", rotulo: "Tipos de proyecto", columna: "Tipo de proyecto" },
  { clave: "cpv", rotulo: "Códigos CPV", columna: "Código CPV" },
];

/** Con menos al año, sus meses son ruido: no tiene relieve, solo fila. */
const MINIMO_RELIEVE = 100;
/** Con menos contratos adjudicados no se dice que una tecnología tenga más o menos competencia. */
const MINIMO_CONTRATOS = 100;

/** Las de un grupo, de más a menos. La API ya las manda ordenadas. */
export const delGrupo = (mercado: Mercado, grupo: Grupo): Ambito[] => mercado.ambitos.filter((a) => a.grupo === grupo);

/** Las que se dibujan: las que tienen volumen y, si llega al mínimo, la elegida. */
export const conRelieve = (lista: readonly Ambito[], elegida: string): Ambito[] =>
  lista.filter((a) => a.actual >= (a.codigo === elegida ? POCAS : MINIMO_RELIEVE));

const mayuscula = (texto: string): string => texto.charAt(0).toUpperCase() + texto.slice(1);

function sube(ambito: Ambito): string {
  const v = variacion(ambito.anterior, ambito.actual);
  if (v === 0) return `${mayuscula(corto(ambito))} sigue igual.`;
  return `${mayuscula(corto(ambito))} ${v > 0 ? "sube" : "baja"} un\u00a0${Math.abs(v)}\u00a0%.`;
}

/** La que más sube y la que más baja entre las que tienen volumen los dos años. */
function extremos(lista: readonly Ambito[]): [Ambito, Ambito] | null {
  const grandes = lista
    .filter((a) => a.anterior >= MINIMO_RELIEVE && a.actual >= MINIMO_RELIEVE)
    .sort((a, b) => variacion(b.anterior, b.actual) - variacion(a.anterior, a.actual));
  const ultimo = grandes.at(-1);
  return grandes.length > 1 && ultimo ? [grandes[0], ultimo] : null;
}

const DETALLE: Readonly<Record<Grupo, (mercado: Mercado) => string>> = {
  fabricante: (m) =>
    `${mil(m.con_fabricante)} de las ${mil(m.ambitos[0].actual)} licitaciones de un año nombran un fabricante.`,
  proyecto: () => "Una licitación puede contar en dos: la de un ERP en la nube suma en ERP y en infraestructura.",
  cpv: () => "Los códigos con más licitaciones de tecnología.",
};

export function titularTecnologias(mercado: Mercado, grupo: Grupo, elegida: Ambito | undefined): Titular {
  const lista = delGrupo(mercado, grupo);
  if (elegida) {
    const rotulo = grupo === "fabricante" ? "los fabricantes" : "los tipos de proyecto";
    const detalle = `Puesto ${lista.indexOf(elegida) + 1} de ${lista.length} entre ${rotulo}.`;
    const mucho = comparable(elegida) && Math.abs(variacion(elegida.anterior, elegida.actual)) > 1;
    return mucho
      ? {
          primera: sube(elegida),
          segunda: `De ${mil(elegida.anterior)} licitaciones a ${mil(elegida.actual)}.`,
          detalle,
        }
      : {
          primera: `${licitaciones(elegida.actual)} de ${enFrase(elegida)} en un año.`,
          segunda: fraseCambio(elegida),
          detalle,
        };
  }
  const detalle = DETALLE[grupo](mercado);
  const par = extremos(lista);
  const primera = lista[0];
  if (!primera) return { primera: "Ninguna licitación en un año.", detalle };
  if (!par) return { primera: `${mayuscula(corto(primera))}, en cabeza.`, detalle };
  return grupo === "fabricante"
    ? { primera: sube(par[0]), segunda: sube(par[1]), detalle }
    : { primera: `${mayuscula(corto(primera))}, en cabeza.`, segunda: sube(par[0]), detalle };
}

/** Las que se encienden en el dibujo: de las que habla el titular. */
export function encendidas(lista: readonly Ambito[], grupo: Grupo, elegida: Ambito | undefined): string[] {
  if (elegida) return [elegida.codigo];
  const par = extremos(lista);
  return [
    ...(grupo === "fabricante" ? [] : lista.slice(0, 1)),
    ...(par ? par.slice(0, grupo === "fabricante" ? 2 : 1) : []),
  ].map((a) => a.codigo);
}

/** El título de la tabla: la competencia de la elegida, o la mayor y la menor del grupo. */
export function competenciaDelGrupo(
  lista: readonly Ambito[],
  todo: Ambito,
  elegida: Ambito | undefined,
): { titulo: string; nota: string } {
  const frase = (a: Ambito, resto: string) => `En ${enFrase(a)}, el ${pctEntero(a.una_oferta_pct!)}${resto}`;
  const LARGA = " de los contratos recibe una sola oferta.";
  const nota = "Ofertas y precio, de los dos últimos años.";
  if (elegida?.una_oferta_pct != null && elegida.actual >= POCAS) {
    const media = todo.una_oferta_pct;
    return {
      titulo: frase(elegida, LARGA) + (media == null ? "" : ` En toda la tecnología, el ${pctEntero(media)}.`),
      nota,
    };
  }
  const medibles = lista
    .filter((a) => a.una_oferta_pct != null && a.contratos >= MINIMO_CONTRATOS)
    .sort((a, b) => b.una_oferta_pct! - a.una_oferta_pct!);
  const ultima = medibles.at(-1);
  if (medibles.length < 2 || !ultima) return { titulo: "Cuánto compran, a qué precio y con cuánta competencia", nota };
  return {
    titulo: `${frase(medibles[0], LARGA)} ${frase(ultima, ".")}`,
    nota: `El más alto y el más bajo entre los que suman ${MINIMO_CONTRATOS} contratos adjudicados o más. ${nota}`,
  };
}
