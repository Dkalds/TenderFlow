/** La ficha de una licitación. Cómo se elige en el mapa y su Score lo prueba `resumen-view.test.tsx`. */
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import { conAmbito } from "@/test/con-ambito";
import { irA } from "@/test/navegacion-superficial";
import type { Cierre } from "../../_lib/cierres";
import { cierre, HOY } from "../../_lib/__tests__/cierre";
import { FichaLicitacion } from "../ficha";

function montar(cambios: Partial<Cierre>) {
  irA("/resumen?tecnologia=SAP");
  render(<FichaLicitacion cierre={cierre(cambios)} />, { wrapper: conAmbito("?tecnologia=SAP") });
}

const MANANA = { dias: 1, dia: "2027-01-01" };

it.each<[string, Partial<Cierre>]>([
  ["Cierra hoy", { dias: 0, dia: HOY }],
  ["Cierra el 1 ene, mañana", MANANA],
  ["Cierra el 1 ene a las 14:00", { ...MANANA, hora: "14:00" }],
  ["Cierra el 2 ene, en 2 días", { dias: 2, dia: "2027-01-02" }],
  ["Cierra el 8 ene a las 14:00", { hora: "14:00" }],
])("dice cuándo: «%s»", (dice, cambios) => {
  montar(cambios);
  expect(screen.getByText(dice)).toBeInTheDocument();
});

it.each<[string, Partial<Cierre>]>([
  ["Alcaldía del Ayuntamiento de Vigo, Galicia", {}],
  ["Junta de Andalucía", { organo: "Junta de Andalucía", ccaa: "Andalucía" }],
  ["Canal de Isabel II", { organo: "Canal de Isabel II", ccaa: null }],
])("dice de quién y de dónde, sin repetir la comunidad: «%s»", (dice, cambios) => {
  montar(cambios);
  expect(screen.getByText(dice)).toBeInTheDocument();
});

it.each<[string, Partial<Cierre>, Record<string, unknown>]>([
  ["su importe y su fase", { fase: "preparing" }, { Importe: "120.000 €", Fase: "Preparando oferta" }],
  ["que el importe no se ha publicado", { importe: null }, { Importe: "Sin publicar" }],
  ["un importe de cero, que no es lo mismo", { importe: 0 }, { Importe: "0 €" }],
  ["cuándo se publicó", { publicada: "2026-12-29T09:00:00Z" }, { Importe: "120.000 €", Publicada: "29 dic" }],
])("enseña %s, y nada que no se sepa", (_caso, cambios, datos) => {
  montar(cambios);
  const leidos = screen
    .getAllByRole("term")
    .map((dt) => [dt.textContent, dt.nextElementSibling?.textContent.replace(/\s/g, " ")]);
  expect(Object.fromEntries(leidos)).toEqual(datos);
});

it.each([
  ["tuya", "Oportunidades", "/oportunidades/1", "/oportunidades/1?tecnologia=SAP"],
  ["parati", "Radar", "/radar?fila=EXP-3", "/radar?tecnologia=SAP&fila=EXP-3"],
  ["otra", "Licitaciones", "/detalle?lic=EXP-9", "/detalle?tecnologia=SAP&lic=EXP-9"],
] as const)("la «%s» se abre en %s, con tu ámbito", (clase, destino, href, conTuAmbito) => {
  montar({ clase, href });
  expect(screen.getByRole("link", { name: `Abrir en ${destino}` })).toHaveAttribute("href", conTuAmbito);
});
