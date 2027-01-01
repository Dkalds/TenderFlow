/**
 * El nombre de una empresa como se lee, no como lo publica el registro: sin forma
 * jurídica y sin mayúsculas. El mapa usa además uno más corto, su marca. Solo cambia
 * la escritura: la identidad sigue siendo `nombre`, tal como llega de la API.
 */

// «, S.A.», «S.L.U.», «SAU», «, S-L.U.», «S.R.L.», «S. COOP.», «, SME».
const FORMA =
  /[\s,]+(?:S\s?[.-]?\s?(?:[AL]\.?\s?[UPL]|R\.?\s?L|M\.?\s?E|A|L|C|COOP|COM)\b\.?|SOCIEDAD (?:AN[OÓ]NIMA|LIMITADA|UNIPERSONAL))\s*$/iu;
const MENORES = new Set(["de", "del", "la", "las", "los", "y", "e", "en", "i", "and", "of", "for", "per"]);
/** Lo que en mayúsculas se publica sin tilde y se escribe con ella. */
const TILDES: readonly [RegExp, string][] = [
  [/([cs])ion$/, "$1ión"],
  [/logia(s?)$/, "logía$1"],
  [/(.)atica(s?)$/, "$1ática$2"],
  [/^(telef|electr)onica(s?)$/, "$1ónica$2"],
  [/enieria(s?)$/, "eniería$1"],
  [/ultoria(s?)$/, "ultoría$1"],
  [/^iberica(s?)$/, "ibérica$1"],
  [/^ingles$/, "inglés"],
  [/^tecnico(s?)$/, "técnico$1"],
];

const capital = (palabra: string) => palabra.charAt(0).toLocaleUpperCase("es") + palabra.slice(1);

function escribe(palabra: string, i: number): string {
  const baja = palabra.toLocaleLowerCase("es");
  if (MENORES.has(baja)) return i ? baja : capital(baja);
  if (baja === "el") return "El";
  // Una sigla (IBM, NTT, T4S) se queda como está.
  if (/\d/.test(palabra) || palabra.replace(/[^\p{L}]/gu, "").length <= 3 || !/[aeiouáéíóú]/.test(baja))
    return palabra.toLocaleUpperCase("es");
  const conTilde = TILDES.reduce((p, [patron, por]) => p.replace(patron, por), baja);
  return conTilde.replace(/(^|[.\-/])(\p{L})/gu, (_, antes: string, letra: string) => antes + letra.toUpperCase());
}

function unaEmpresa(nombre: string): string {
  let limpio = nombre.replace(/\s*\([^)]*\)?\s*$/, "").trim();
  for (let previo = ""; previo !== limpio;) {
    previo = limpio;
    limpio = limpio.replace(FORMA, "").replace(/[\s,;-]+$/, "");
  }
  const enMayusculas = limpio === limpio.toLocaleUpperCase("es");
  const enMinusculas = limpio === limpio.toLocaleLowerCase("es");
  if (!enMayusculas && !enMinusculas) return limpio;
  return limpio.split(/\s+/).map(escribe).join(" ");
}

/** «NTT Data Spain y Avvale España», con «e» delante de una i. */
const junta = (partes: readonly string[]) =>
  partes.reduce((a, b, i) => (i < partes.length - 1 ? `${a}, ${b}` : `${a} ${/^h?i(?!e)/i.test(b) ? "e" : "y"} ${b}`));

/** Las empresas de una unión que se publica como «UNA, S.L. - OTRA, S.A.». */
function socias(nombre: string): string[] {
  const partes = nombre
    .split(/\s+[-–/]\s+/)
    .map(unaEmpresa)
    .filter(Boolean);
  return partes.length > 1 && FORMA.test(nombre.split(/\s+[-–/]\s+/)[0]) ? partes : [unaEmpresa(nombre)];
}

export const nombreEmpresa = (nombre: string): string => junta(socias(nombre)) || nombre;

/** Lo que describe a muchas empresas y no distingue a ninguna. */
const GENERICAS = new Set(
  `soluciones solutions solution servicios services service serveis sistemas systems tecnología tecnologías tecnologia
  tecnologias technologies technology technological españa spain espagne iberia ibérica iberica informática informatica
  consulting consultoría consultoria consultores asesores global group grupo grup utetelecomunicaciones comunicaciones corporate
  business advanced advance direct internet networks software digital international ingeniería ingenieria it`.split(
    /\s+/,
  ),
);

function marca(nombre: string): string {
  const palabras = nombre.replace(/,.*$/, "").split(" ");
  const es = (palabra: string) => GENERICAS.has(palabra.toLocaleLowerCase("es"));
  // «Informática El Corte Inglés» y «Grupo Oesía» se conocen por lo que va detrás.
  const conCabeza = /^(?:inform[aá]tica|grupo)$/i.test(palabras[0]) && palabras[1] && !MENORES.has(palabras[1]);
  const sinCabeza = conCabeza ? palabras.slice(1) : palabras;
  const hasta = sinCabeza.findIndex((palabra, i) => i > 0 && es(palabra));
  const corta = hasta < 0 ? sinCabeza : sinCabeza.slice(0, hasta);
  while (corta.length > 1 && MENORES.has(corta[corta.length - 1].toLowerCase())) corta.pop();
  return corta.length && !corta.every(es) ? corta.join(" ") : nombre;
}

/**
 * El nombre de cada empresa en el mapa. Si dos comparten marca (Seidor Consulting y
 * Seidor Solutions) las dos conservan el suyo entero: el corto las haría la misma.
 */
export function nombresCortos(nombres: readonly string[]): Map<string, string> {
  const cortos = new Map(nombres.map((nombre) => [nombre, junta(socias(nombre).map(marca)) || nombre]));
  const veces = new Map<string, number>();
  for (const corto of cortos.values()) veces.set(corto, (veces.get(corto) ?? 0) + 1);
  for (const [nombre, corto] of cortos) if ((veces.get(corto) ?? 0) > 1) cortos.set(nombre, nombreEmpresa(nombre));
  return cortos;
}
