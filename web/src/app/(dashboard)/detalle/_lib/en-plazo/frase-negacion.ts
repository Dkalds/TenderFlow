/** Lo que niega en una frase: «sin», «que no sean de», «excepto las». Sobre texto ya sin tildes ni mayúsculas. */
import { LETRAS } from "./frase-cifras";

/** «Menos las», pero no «o menos», «al menos» ni «menos de dos», que ponen un tope. */
const MENOS = `(?<!(?:^|\\s)(?:o|al|lo)\\s+)menos(?! de (?:\\d|(?:${LETRAS})(?![a-z])))`;
const NO = `sin|${MENOS}|excepto|exceptuando|salvo|fuera|quita(?:r|ndo)?|exclu(?:ye|yendo|ir)|tampoco|ni|no|nada`;
/** Lo que cabe entre el «no» y lo que niega: «no quiero ver nada de», «que no hayan sido». */
const ENTRE_MEDIAS =
  "de|en|del|al?|l[ao]s?|el|una?s?|unos|con|por|para|ni|tampoco|nada|que|se|me|tambien|quiero|busco|ver|contar|interesan?|" +
  "inclu(?:ir|y[ae][ns]?)|sean?|son|est[ae]n?|han?|hayan?|hay|sido|fue|fueron|ten(?:er|gan?)|tienen?|licitacion(?:es)?|concursos?|contratos?";
/** Lo que niega a lo que lleve detrás. */
export const NO_A = `(?<![a-z])(?:${NO}) +(?:(?:${ENTRE_MEDIAS}) +)*`;
/** A un nombre también lo niegan «que no hayan sido publicadas por» y «sin procedimiento». */
const DE_NOMBRE = "publicad[ao]s?|publicaron|procedimientos?|tecnologias?|tipos?|organos?";
export const NIEGA = new RegExp(`(?<![a-z])(?:${NO}) +(?:(?:${ENTRE_MEDIAS}|${DE_NOMBRE}) +)*$`);
/** Lo mismo delante de una fecha o una cifra. */
export const NEGADO = `(?:que )?(?:(${NO}) (?:(?:${ENTRE_MEDIAS}) +)*)?`;
/** Un «no» que no niega nada de lo leído. «No más de 3» es un tope, y «nada más que», «solo». */
export const NO_SUELTO = new RegExp(`(?<![a-z-])(?:${NO})(?= )(?! (?:(?:mas|menos) de \\d|mas que |mas $))`, "g");

/** Lee los trozos que casen y los tapa con espacios, salvo los que `leer` diga que no eran eso (`false`). */
export function tapar(texto: string, patron: string, leer: (...grupos: string[]) => boolean | void): string {
  const trozo = new RegExp(`(?<![a-z\\d])(?:${patron})(?![a-z\\d])`, "g");
  return texto.replace(trozo, (todo: string, ...grupos: string[]) =>
    leer(...grupos) === false ? todo : " ".repeat(todo.length),
  );
}
