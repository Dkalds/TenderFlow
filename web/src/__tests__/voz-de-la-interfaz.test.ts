import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { parse } from "@babel/parser";
import type { CallExpression, Node } from "@babel/types";
import { beforeAll, describe, expect, it } from "vitest";

/**
 * La voz de la interfaz: tuteo peninsular, y una consola que no narra cómo está
 * hecha (`docs/UX_AUDIT.md`, «Aspecto de plantilla en la consola»).
 *
 * Se parsea cada fichero con `@babel/parser` y se leen solo los nodos que pueden
 * llegar a pantalla: texto JSX, cadenas y trozos de plantilla. Una regex sobre
 * el fichero contaría los comentarios y no vería el texto JSX de varias líneas.
 *
 * - **Voseo y vosotros**: todo `web/src` salvo los tests.
 * - **Narración de la implementación**: todo salvo `lib/` (mensajes de error de
 *   C2, valores que no se enseñan) y `app/(publico)/` (el aviso legal y la
 *   página de seguridad hablan del servidor porque es el dato exacto).
 */

const SRC = path.resolve(__dirname, "..");

/**
 * Formas de voseo (y de vosotros), sin distinguir mayúsculas. El imperativo de
 * vos lleva tilde en la última sílaba («guardá») y la pierde con un pronombre
 * detrás («guardalo»): van las dos series. «animate» no está a propósito: es
 * también la clase `animate-*` de Tailwind.
 */
// prettier-ignore
const VOSEO = [
  // Imperativo, verbos en -ar.
  "usá", "probá", "cerrá", "guardá", "creá", "revisá", "mirá", "esperá", "cambiá", "borrá",
  "eliminá", "seleccioná", "completá", "confirmá", "intentá", "reintentá", "contactá",
  "configurá", "activá", "desactivá", "descargá", "editá", "actualizá", "recargá", "avisá",
  "iniciá", "cancelá", "aceptá", "continuá", "copiá", "pegá", "filtrá", "ordená", "exportá",
  "importá", "invitá", "asigná", "marcá", "desmarcá", "arrastrá", "soltá", "tocá", "pulsá",
  "presioná", "ingresá", "agregá", "buscá", "entrá", "andá", "empezá", "comenzá", "dejá",
  "llevá", "pasá", "quitá", "sacá", "mandá", "enviá", "compará", "ajustá", "anotá", "apuntá",
  "registrá", "vinculá", "conectá", "desconectá", "programá", "comprobá", "verificá",
  "aplicá", "indicá",
  // Imperativo, verbos en -er e -ir.
  "volvé", "hacé", "poné", "tené", "leé", "escogé", "mové", "resolvé", "devolvé", "escribí",
  "abrí", "subí", "pedí", "decí", "añadí", "compartí", "salí", "definí", "elegí", "seguí",
  "repetí", "permití", "incluí", "excluí", "descubrí", "recibí", "preferí", "decidí",
  // Imperativo con pronombre.
  "fijate", "asegurate", "acordate", "olvidate", "quedate", "suscribite",
  "contanos", "decinos", "escribinos", "avisanos", "mandanos", "contame", "decime", "avisame",
  "escribime", "probalo", "guardalo", "revisalo", "miralo", "hacelo", "ponelo", "decilo",
  "pasalo", "dejalo", "borralo", "eliminalo", "cambialo",
  // Presente de vos.
  "podés", "tenés", "querés", "sabés", "perdés", "hacés", "ponés", "debés", "necesitás",
  "usás", "buscás", "encontrás", "empezás", "guardás", "elegís", "escribís", "decís", "venís",
  "pedís", "seguís", "preferís", "recibís",
  // Vosotros: «las oportunidades de tu equipo», no «vuestras oportunidades».
  "vosotros", "vosotras", "vuestro", "vuestra", "vuestros", "vuestras",
];

/**
 * Palabras de quien construye la consola, no de quien la usa. `API` no está:
 * en Ajustes › Claves de API y en Ops › Estado la API es el producto.
 */
const NARRACION = [
  "backends?",
  "frontends?",
  "endpoints?",
  "servidor(?:es)?",
  "corpus",
  "fixtures?",
  "payloads?",
  "snake_case",
  "se\\s+pintan?",
  "pintamos",
  "denominador(?:es)?",
  "renderiza\\p{L}*",
  "hardcode\\p{L}*",
];

/**
 * Frontera de palabra que no parte identificadores: `data-testid="endpoint-url"`
 * o la clave de consulta `"api-keys"` no son texto, y `\b` de JavaScript no
 * reconoce las letras con tilde como parte de una palabra.
 */
const palabra = (alternativas: string[]) =>
  new RegExp(`(?<![\\p{L}\\p{N}_-])(?:${alternativas.join("|")})(?![\\p{L}\\p{N}_-])`, "giu");

const RE_VOSEO = palabra(VOSEO);
const RE_NARRACION = palabra(NARRACION);

const esConsola = (rel: string) => !rel.startsWith("lib/") && !rel.startsWith("app/(publico)/");

/** Casos legítimos, por fichero relativo a `src/` → término exacto → motivo. **Solo puede encoger.** */
const EXCEPCIONES: Record<string, Record<string, string>> = {};

interface Texto {
  texto: string;
  /** Línea (1-based) del carácter `indice` de `texto`: el texto JSX ocupa varias. */
  linea: (indice: number) => number;
}

interface Hallazgo {
  fichero: string;
  linea: number;
  termino: string;
  texto: string;
}

/** Nodos que pueden llegar a pantalla. */
function textosVisibles(fuente: string, nombre = "fuente.tsx"): Texto[] {
  const { program } = parse(fuente, {
    sourceType: "module",
    plugins: nombre.endsWith(".tsx") ? ["typescript", "jsx"] : ["typescript"],
  });
  const textos: Texto[] = [];
  // `inicio`: dónde empieza `texto` en la fuente.
  const anotar = (texto: string, inicio: number) => {
    textos.push({ texto, linea: (i) => fuente.slice(0, inicio + i).split("\n").length });
  };

  const visitar = (valor: unknown): void => {
    if (Array.isArray(valor)) {
      valor.forEach(visitar);
      return;
    }
    if (!esNodo(valor)) return;
    const nodo = valor;
    switch (nodo.type) {
      // Rutas de módulo y lo que solo lee quien desarrolla.
      case "ImportDeclaration":
      case "ExportAllDeclaration":
      case "ImportExpression":
        return;
      case "ExportNamedDeclaration":
        visitar(nodo.declaration);
        return;
      case "CallExpression":
        if (esConsoleOImport(nodo.callee)) return;
        break;
      // Las claves de un objeto o de un enum no se leen; su valor, sí.
      case "ObjectProperty":
        visitar(nodo.value);
        return;
      case "TSEnumMember":
        visitar(nodo.initializer);
        return;
      case "JSXText":
        // En crudo: decodificada, una entidad (`&nbsp;`) mide menos y corre la línea.
        if (nodo.value.trim()) anotar(fuente.slice(nodo.start ?? 0, nodo.end ?? 0), nodo.start ?? 0);
        return;
      case "StringLiteral":
        anotar(nodo.value, (nodo.start ?? 0) + 1);
        return;
      case "TemplateElement":
        anotar(nodo.value.cooked ?? nodo.value.raw, nodo.start ?? 0);
        return;
      default:
        // Un tipo no se pinta; `x as T`, `x!` o un enum llevan dentro algo que sí.
        if (nodo.type.startsWith("TS") && !TS_CON_VALOR.test(nodo.type)) return;
    }
    Object.values(nodo).forEach(visitar);
  };

  visitar(program);
  return textos;
}

const TS_CON_VALOR = /^TS(?:As|Satisfies|NonNull|Instantiation|TypeAssertion|Enum|Module|Export|ParameterProperty)/;

const esNodo = (valor: unknown): valor is Node =>
  typeof valor === "object" && valor !== null && "type" in valor && typeof valor.type === "string";

const esConsoleOImport = (callee: CallExpression["callee"]) =>
  callee.type === "Import" ||
  (callee.type === "Identifier" && callee.name === "require") ||
  (callee.type === "MemberExpression" && callee.object.type === "Identifier" && callee.object.name === "console");

function buscar(textos: Texto[], re: RegExp, fichero: string): Hallazgo[] {
  const hallazgos: Hallazgo[] = [];
  for (const { linea, texto } of textos) {
    for (const m of texto.matchAll(re)) {
      hallazgos.push({
        fichero,
        linea: linea(m.index ?? 0),
        termino: m[0].toLowerCase().replace(/\s+/g, " "),
        texto: texto.trim().replace(/\s+/g, " ").slice(0, 90),
      });
    }
  }
  return hallazgos;
}

/** Los ficheros que pintan, relativos a `src/`. `src/test/` es la infraestructura de los tests. */
const ficherosFuente = () =>
  readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .map((ruta) => ruta.split(path.sep).join("/"))
    .filter((ruta) => /\.tsx?$/.test(ruta) && !/\.(test|spec|d)\.tsx?$/.test(ruta))
    .filter((ruta) => !/(^|\/)(__tests__|generated)\/|^test\//.test(ruta));

const formato = (hs: Hallazgo[]) =>
  hs.map((h) => `  src/${h.fichero}:${h.linea} «${h.termino}» — ${h.texto}`).join("\n");

const exceptuado = (h: Hallazgo) => Boolean(EXCEPCIONES[h.fichero]?.[h.termino]);

describe("controles del propio escáner (un trinquete que no ve nada pasa siempre)", () => {
  const MUESTRA = [
    'import { x } from "@/components/prefetch-servidor";',
    "// Antes decía «Guardá los cambios» y «calculado en backend».",
    'type Origen = "backend" | "frontend";',
    'const claves = { endpoint: "/api/v1/x", "servidor": 1 };',
    'console.warn("sin respuesta del backend");',
    'const lazy = () => import("./endpoint-panel");',
    'const testId = "endpoint-url";',
    'toast.error("Probá de nuevo en unos segundos");',
    "const aviso = `Guardalo ${n} veces`;",
    "export function Vista() {",
    "  return (",
    '    <p title="Dato calculado en backend">',
    "      Revisá las",
    "      oportunidades de vuestro equipo; el total no se pinta.",
    "    </p>",
    "  );",
    "}",
  ].join("\n");

  it("encuentra el voseo en toasts, plantillas y texto JSX de varias líneas", () => {
    const hs = buscar(textosVisibles(MUESTRA), RE_VOSEO, "muestra.tsx");
    expect(hs.map((h) => [h.linea, h.termino])).toEqual([
      [8, "probá"],
      [9, "guardalo"],
      [13, "revisá"],
      [14, "vuestro"],
    ]);
  });

  it("encuentra la narración en props y texto JSX, y no en comentarios, imports, tipos, claves ni console", () => {
    const hs = buscar(textosVisibles(MUESTRA), RE_NARRACION, "muestra.tsx");
    expect(hs.map((h) => [h.linea, h.termino])).toEqual([
      [12, "backend"],
      [14, "se pinta"],
    ]);
  });
});

describe("voz de la interfaz en web/src", () => {
  const voseo: Hallazgo[] = [];
  const narracion: Hallazgo[] = [];
  const ficheros = ficherosFuente();

  beforeAll(() => {
    for (const rel of ficheros) {
      const textos = textosVisibles(readFileSync(path.join(SRC, rel), "utf8"), rel);
      voseo.push(...buscar(textos, RE_VOSEO, rel));
      if (esConsola(rel)) narracion.push(...buscar(textos, RE_NARRACION, rel));
    }
  }, 60_000);

  it("recorre el árbol de verdad (si no encuentra ficheros, los otros casos no dicen nada)", () => {
    expect(ficheros.length).toBeGreaterThan(400);
  });

  it("habla de tú: ni voseo ni vosotros", () => {
    const hs = voseo.filter((h) => !exceptuado(h));
    expect(hs, `La casa tutea («Guarda», «Revisa», «tu equipo»):\n${formato(hs)}`).toEqual([]);
  });

  it("la consola no narra su implementación", () => {
    const hs = narracion.filter((h) => !exceptuado(h));
    expect(
      hs,
      "Dilo en lenguaje de usuario: «estimación», «parcial: solo las N primeras», " +
        `«sin datos suficientes», «no se muestra»…\n${formato(hs)}`,
    ).toEqual([]);
  });

  it("cada excepción sigue haciendo falta (la lista solo encoge)", () => {
    const vivas = new Set([...voseo, ...narracion].map((h) => `${h.fichero} «${h.termino}»`));
    const muertas = Object.entries(EXCEPCIONES)
      .flatMap(([fichero, terminos]) => Object.keys(terminos).map((termino) => `${fichero} «${termino}»`))
      .filter((excepcion) => !vivas.has(excepcion));
    expect(muertas, "Quita estas excepciones de EXCEPCIONES: ya no hacen falta").toEqual([]);
  });
});
