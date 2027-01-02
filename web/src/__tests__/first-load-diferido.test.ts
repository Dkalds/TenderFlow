/**
 * Lo que cada pantalla del dashboard deja fuera de su First Load.
 *
 * El First Load de una ruta es el grafo de imports **estáticos** de su página y
 * sus layouts; lo que cuelga de un `next/dynamic` o un `React.lazy` va en un
 * chunk aparte. Por eso se puede fijar sin build: se importa la pantalla y se
 * comprueba que ninguno de los módulos que difiere se ha evaluado. El build no
 * sirve para esto (Turbopack nombra los chunks por hash); el techo de
 * `web/bundle-budget.json` es la red gruesa y esto, la fina.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

const TABLA = ["@tanstack/react-table", "@/components/ui/data-table"];
const FORMULARIOS = ["react-hook-form", "@hookform/resolvers/zod", "zod/mini"];
const MENUS = ["@radix-ui/react-dropdown-menu", "@radix-ui/react-popover"];
const SELECT = "@/components/ui/select";
const SHEET = "@/components/ui/sheet";
const DIALOG = "@radix-ui/react-dialog";
const EDITOR_AMBITO = "@/components/layout/scope-editor";
const COMPARADOR = "@/components/comparator";
const CIERRE_ASISTIDO = "@/components/pursuits/adjudicacion-detectada";
const EDITOR_ETIQUETAS = "@/components/etiquetas/etiquetas-objeto";
const BANDEJAS = [
  "@/components/pliego/comparacion-bandeja",
  "@/app/(dashboard)/radar/_components/radar-proximas",
  "@/app/(dashboard)/radar/_components/radar-subcontratas",
];
const PRIMEROS_PASOS = "@/app/(dashboard)/resumen/_components/primeros-pasos-banda";

const PREGUNTA_NIF = "@/app/(dashboard)/resumen/_components/pregunta-nif";

const PEDIR_TECNOLOGIAS = "@/app/(dashboard)/equipo/_components/pedir-tecnologias";

const PERIODO = "@/components/console/periodo-selector";
const PESTANAS_PANEL = "@/components/console/panel-tabs";

const CUENTA_NUEVA = [PRIMEROS_PASOS, PREGUNTA_NIF, PEDIR_TECNOLOGIAS];
const DE_UNA_VISTA = [CIERRE_ASISTIDO, EDITOR_ETIQUETAS, PERIODO, PESTANAS_PANEL];
const SUELTOS = [SELECT, SHEET, DIALOG, EDITOR_AMBITO, COMPARADOR, ...DE_UNA_VISTA, ...CUENTA_NUEVA];
const LIBRERIAS = ["recharts", "react-markdown", "cmdk", "sonner"];
const VIGILADOS = [TABLA, FORMULARIOS, MENUS, BANDEJAS, SUELTOS, LIBRERIAS].flat();

const cargados = new Set<string>();

// Los mocks se registran en cada prueba: `vi.resetModules()` no vacía su
// registro y cada factoría corre una vez, así que lo que cargó una prueba
// anterior no se anotaría en las siguientes.
beforeEach(() => {
  vi.resetModules();
  cargados.clear();
  for (const modulo of VIGILADOS) {
    vi.doUnmock(modulo);
    vi.doMock(modulo, (original) => {
      cargados.add(modulo);
      return original();
    });
  }
});

// La primera importación de una pantalla transforma su grafo entero.
describe("First Load del dashboard: lo que se carga al usarse", { timeout: 60_000 }, () => {
  it.each<[string, () => Promise<unknown>, string[]]>([
    [
      "el marco (rail, barra de ámbito, overlays)",
      () => import("@/components/layout/console-frame"),
      [SELECT, SHEET, EDITOR_AMBITO, ...MENUS, "react-markdown", "cmdk", "recharts", "sonner"],
    ],
    ["el Toaster común", () => import("@/components/toaster"), ["sonner"]],
    [
      "/detalle",
      () => import("@/app/(dashboard)/detalle/_components/en-plazo-view"),
      [...TABLA, SELECT, SHEET, COMPARADOR, "@radix-ui/react-popover", "zod/mini", "react-markdown"],
    ],
    [
      "/resumen",
      () => import("@/app/(dashboard)/resumen/_components/resumen-view"),
      // Ni tabla ni gráfico: el mapa es SVG a mano.
      [...TABLA, "recharts", ...CUENTA_NUEVA],
    ],
    ["/competencia", () => import("@/app/(dashboard)/competencia/_components/competidores-view"), ["recharts"]],
    ["/organos (reparto)", () => import("@/app/(dashboard)/organos/_components/reparto"), ["recharts"]],
    ["/investigador", () => import("@/app/(dashboard)/investigador/page"), [SELECT]],
    [
      "/oportunidades/[id]",
      () => import("@/app/(dashboard)/oportunidades/[id]/_components/ficha-view"),
      ["zod/mini", "react-hook-form", "recharts", SELECT, CIERRE_ASISTIDO, DIALOG],
    ],
    [
      "/oportunidades",
      () => import("@/app/(dashboard)/oportunidades/page"),
      [SELECT, DIALOG, EDITOR_ETIQUETAS, PERIODO, PESTANAS_PANEL, "@radix-ui/react-dropdown-menu"],
    ],
    [
      "/radar",
      () => import("@/app/(dashboard)/radar/_components/radar-view"),
      [...BANDEJAS, SHEET, DIALOG, PEDIR_TECNOLOGIAS],
    ],
    ["/mi-watchlist", () => import("@/app/(dashboard)/mi-watchlist/page"), [EDITOR_ETIQUETAS, SHEET, DIALOG]],
    // El diálogo de «cambios sin guardar» llega con el primer cambio.
    ["/mi-perfil", () => import("@/app/(dashboard)/mi-perfil/page"), [...MENUS, SELECT, SHEET, DIALOG]],
    ["/equipo", () => import("@/app/(dashboard)/equipo/page"), FORMULARIOS],
    ["/direccion", () => import("@/app/(dashboard)/direccion/page"), [...MENUS, SELECT, DIALOG]],
  ])("%s no carga lo que difiere", async (_pantalla, cargar, diferidos) => {
    await cargar();
    expect(diferidos.filter((modulo) => cargados.has(modulo))).toEqual([]);
  });

  it("la comprobación muerde: importar un formulario de verdad sí los carga", async () => {
    await import("@/app/(dashboard)/equipo/_components/conexiones/formulario-llave");
    expect(FORMULARIOS.filter((modulo) => cargados.has(modulo))).toEqual(FORMULARIOS);
  });
});
