/**
 * Qué hoja de Empresa abre cada fragmento de la URL. Los cuatro primeros están enlazados
 * desde el resto de la consola (`?tab=organizacion#nif`): no se renombran.
 */
const HOJAS = {
  nif: "nif",
  "datos-oferta": "datos",
  biblioteca: "biblioteca",
  tecnologias: "ambito",
  papeles: "certificaciones",
  facturacion: "facturacion",
  contratos: "referencias",
  perfiles: "perfiles_equipo",
} as const;

export type Editor = (typeof HOJAS)[keyof typeof HOJAS];

/** Donde se crea una organización, propia de quien aún no tiene o «otra más». */
export const ANCLA_NUEVA = "nueva-organizacion";

/** Las que cambian lo que acredita la empresa: quien no administra no las abre. */
const SOLO_GESTORES: ReadonlySet<Editor> = new Set([
  "certificaciones",
  "facturacion",
  "referencias",
  "perfiles_equipo",
]);

/** El espacio personal no concurre: solo tiene documentos y tecnologías. */
const SIN_EMPRESA: ReadonlySet<Editor> = new Set(["biblioteca", "ambito"]);

export function editorDe(ancla: string, canManage: boolean, esPersonal = false): Editor | undefined {
  const editor = Object.hasOwn(HOJAS, ancla) ? HOJAS[ancla as keyof typeof HOJAS] : undefined;
  if (!editor || (esPersonal && !SIN_EMPRESA.has(editor))) return undefined;
  return canManage || !SOLO_GESTORES.has(editor) ? editor : undefined;
}

export function anclaDe(editor: Editor): string {
  return Object.entries(HOJAS).find(([, cual]) => cual === editor)?.[0] ?? "";
}
