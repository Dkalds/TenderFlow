/** Qué está marcado, qué página se pinta y qué se exporta: las funciones puras de la tabla de Detalle. */
import { describe, it, expect, vi } from "vitest";
import { descargarBlob } from "@/lib/export";
import { descargarSeleccion } from "../_components/detalle-seleccion";
import { buildCsv } from "../_lib/csv";
import {
  nextSorting,
  pageIdsOf,
  pageWindowFor,
  toggleAllPageSelection,
  toggleRowSelection,
  totalPagesFor,
} from "../_hooks/detalle-table-model";
import { row } from "./detalle-fixtures";

vi.mock("@/lib/export", () => ({ descargarBlob: vi.fn() }));

const FILAS = [row({ id_externo: "A" }), row({ id_externo: "B" })];

// El ciclo asc → desc → sin orden, en `use-detalle-table.test.tsx`.
it("cambiar de columna reinicia el orden en ascendente", () => {
  expect(nextSorting([{ id: "importe", desc: true }], "titulo")).toEqual([{ id: "titulo", desc: false }]);
});

describe("selección", () => {
  it("alternar una fila no muta el estado recibido", () => {
    const actual = { A: true } as const;
    expect(toggleRowSelection(actual, "B")).toEqual({ A: true, B: true });
    expect(actual).toEqual({ A: true });
  });

  it("select-all marca o desmarca la página sin tocar lo seleccionado en otras", () => {
    expect(toggleAllPageSelection({ Z: true }, FILAS, false)).toEqual({ Z: true, A: true, B: true });
    expect(toggleAllPageSelection({ Z: true, A: true, B: true }, FILAS, true)).toEqual({ Z: true });
  });
});

describe("paginación", () => {
  it("al scoring se le piden los id_externo visibles, sin los vacíos", () => {
    expect(pageIdsOf([...FILAS, row({ id_externo: "" })])).toEqual(["A", "B"]);
    expect(pageIdsOf(undefined)).toEqual([]);
  });

  it("una página como mínimo aunque no haya resultados", () => {
    expect([0, 26, 50].map((total) => totalPagesFor(total, 25))).toEqual([1, 2, 2]);
  });

  it.each([
    ["se recorta al principio", 0, 10, undefined, [0, 1, 2]],
    ["lleva dos a cada lado", 5, 10, undefined, [3, 4, 5, 6, 7]],
    ["se recorta al final", 9, 10, undefined, [7, 8, 9]],
    ["con una sola página es ella", 0, 1, undefined, [0]],
    // Vistas la 0 y la 1, y conocido el cursor de la 2: hasta ahí se puede ir.
    ["no ofrece páginas sin cursor conocido", 1, 10, 3, [0, 1, 2]],
    ["ni la segunda si no se conoce el suyo", 0, 10, 1, [0]],
  ])("la ventana %s", (_, pagina, total, alcanzables, ventana) => {
    expect(pageWindowFor(pagina, total, alcanzables)).toEqual(ventana);
  });
});

describe("buildCsv", () => {
  const CABECERA =
    "Expediente;Título;Órgano de contratación;Importe (€);Estado;Publicación;Comunidad;CPV;Tecnología;Fecha límite;Score;Identificador";

  it("emite la cabecera, con sus columnas en orden, aunque no haya filas", () => {
    expect(buildCsv([])).toBe(CABECERA);
  });

  it("dice lo mismo que la pantalla: sin códigos, con coma decimal y la hora de Madrid", () => {
    const fila = row({
      id_externo: "placsp:1",
      expediente: "2026/45",
      importe: 783116.25,
      estado: "PUB",
      tecnologia: "CLOUD_INFRA,DESARROLLO",
      fecha_publicacion: "2026-12-03T00:00:00",
      fecha_limite: "2027-01-05T13:00:00Z",
    });
    const [, linea] = buildCsv([{ ...fila, score: 80 }]).split("\n");
    expect(linea).toBe(
      "2026/45;;;783116,25;Publicada;2026-12-03;;;Infraestructura, cloud y redes · Desarrollo de software;2027-01-05 14:00;80;placsp:1",
    );
  });

  it.each([
    // Punto y coma, como el CSV de la API: con coma, Excel en español no separa columnas.
    ["entrecomilla el separador", { titulo: "Obras, fase 2; lote 1", importe: 9 }, '"Obras, fase 2; lote 1";;9;;;;;'],
    ["duplica las comillas internas", { titulo: 'Obras con "acta"' }, '"Obras con ""acta""";;;;;;;'],
    ["entrecomilla los saltos de línea", { titulo: "uno\ndos" }, '"uno\ndos";;;;;;;'],
    ["escribe los nulos como celda vacía", {}, ";;;;;;;"],
    ["no toca un importe negativo: es un número, no una fórmula", { importe: -50 }, ";;-50;;;;;"],
    // Texto de terceros que Excel ejecutaría al abrirlo.
    [
      "neutraliza una fórmula",
      { titulo: '=HYPERLINK("https://evil.example","ver")' },
      `"'=HYPERLINK(""https://evil.example"",""ver"")";;;;;;;`,
    ],
    ["neutraliza la que empieza por @", { titulo: "@SUM(1+1)" }, "'@SUM(1+1);;;;;;;"],
    ["neutraliza la que empieza por -", { titulo: "-2+3" }, "'-2+3;;;;;;;"],
    // Algunos motores recortan los blancos antes de decidir si es una fórmula.
    ["neutraliza la que lleva blancos delante", { titulo: "  =cmd|' /C calc'!A0" }, "'  =cmd|' /C calc'!A0;;;;;;;"],
  ])("%s", (_, cambios, celdas) => {
    expect(buildCsv([row({ id_externo: "A", ...cambios })])).toBe(`${CABECERA}\nA;${celdas};;;A`);
  });
});

it("descargarSeleccion entrega el CSV con el BOM de UTF-8, sin el cual Excel rompe las tildes", async () => {
  descargarSeleccion([row({ id_externo: "A", titulo: "Gestión" })]);
  const blob = vi.mocked(descargarBlob).mock.calls[0][1];
  const bytes = new Uint8Array(await blob.arrayBuffer());
  expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
});
