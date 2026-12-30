import { it, expect } from "vitest";
import { estadoLabel } from "@/lib/estados";

it.each([
  ["PUB", "Publicada"],
  ["EV", "Evaluación"],
  ["ADJ", "Adjudicada"],
  // Fases de la PSCP catalana sin equivalente en PLACSP.
  ["AGR", "Publicación agregada"],
  ["EJEC", "En ejecución"],
  ["CPM", "Consulta preliminar"],
  // Una etiqueta ya resuelta se queda igual, y un código nuevo de la fuente sale crudo.
  ["Publicada", "Publicada"],
  ["XYZ", "XYZ"],
  // El vacío es vacío, no «Desconocido».
  [null, ""],
  [undefined, ""],
])("estadoLabel(%s) es «%s»", (codigo, etiqueta) => {
  expect(estadoLabel(codigo)).toBe(etiqueta);
});
