/**
 * «Mejor puntuadas» dice de dónde sale cuando el ranking no puntuó todo el órgano (ADR-026):
 * sin la nota se leería como el de todas sus licitaciones.
 */
import { expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Schemas } from "@/lib/api-types";
import { MejorPuntuadas } from "../_components/mejor-puntuadas";

const ITEMS: Schemas["TopScored"][] = [
  { id_externo: "L-1", titulo: "Mantenimiento SAP", score: 82, banda: "Caliente" },
  { id_externo: "L-2", titulo: "Licencias Microsoft", score: 64, banda: "Atractiva" },
];
const DESDE = "Puntuadas entre las publicadas después del 12 mar 2024.";

const pintar = (props: Partial<Parameters<typeof MejorPuntuadas>[0]>) =>
  render(<MejorPuntuadas items={ITEMS} {...props} />, { wrapper: TooltipProvider });

it("cada título abre su ficha y lleva su importe solo si se publicó", () => {
  pintar({ items: [{ ...ITEMS[0], url: "https://fuente.example/1", importe: 12_500 }, ITEMS[1]] });
  expect(screen.getByRole("link", { name: "Mantenimiento SAP" })).toHaveAttribute("href", "/detalle?lic=L-1");
  expect(screen.getAllByRole("link")).toHaveLength(2);
  expect(screen.getAllByText(/€$/)).toHaveLength(1);
});

it("dice en qué estado está cada una, con su importe si lo hay", () => {
  const [sap, licencias] = ITEMS;
  pintar({
    items: [
      { ...sap, importe: 12_500, estado_desc: "Adjudicada" },
      { ...licencias, estado_desc: "Publicada" },
    ],
  });
  expect(screen.getByText(/^12\.500\s€, Adjudicada$/)).toBeInTheDocument();
  expect(screen.getByText("Publicada")).toBeInTheDocument();
});

it("sin corte no añade nota", () => {
  pintar({});
  expect(screen.queryByText(/Puntuadas entre/)).toBeNull();
});

it.each([
  ["desde qué fecha puntúa", { corte: "2024-03-12" }, [DESDE]],
  [
    "lo mismo aunque no haya ninguna puntuada",
    { items: [], corte: "2024-03-12" },
    ["Ninguna puntuada en el tramo que entra en el ranking.", DESDE],
  ],
  ["que solo puntúa las que tienen fecha", { corte: null }, ["Puntuadas entre las que tienen fecha de publicación."]],
])("con corte dice %s", (_caso, props, textos) => {
  pintar({ truncado: true, ...props });
  for (const texto of textos) expect(screen.getByText(texto)).toBeInTheDocument();
});
