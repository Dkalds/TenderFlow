/**
 * La ficha de un día, o de varios seguidos: las de más importe, qué pasa si no llegan
 * y a qué día se pasa. Cómo se llega a ella y qué cuenta como tuyo lo prueba
 * `resumen-view.test.tsx`.
 */
import type { ComponentProps } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => import("@/test/navegacion-superficial"));

import type { LicitacionSummary } from "@/lib/api-types";
import { conAmbito } from "@/test/con-ambito";
import { irA } from "@/test/navegacion-superficial";
import { apiDoble } from "@/test/respuesta-api";
import { FichaCierres } from "../ficha-cierres";

const LICITACIONES = "GET /api/v1/licitaciones/cursor";
const FILAS: LicitacionSummary[] = [
  {
    id_externo: "S&C 2026/58",
    titulo: "Soporte del padrón",
    organo_contratacion: "Alcaldía del Ayuntamiento de Vigo",
    importe: 250_000,
  },
  { id_externo: "EXP-2", titulo: "Licencias ofimáticas", organo_contratacion: "Universidad de León", importe: null },
  { id_externo: "EXP-3", titulo: "Nube híbrida", organo_contratacion: null, importe: 0 },
];

/** El viernes 8 de enero, con `count` cierres, salvo que `cambios` diga otra cosa. */
function montar(
  count: number,
  respuesta: [number, unknown],
  ambito = "",
  cambios: Partial<ComponentProps<typeof FichaCierres>> = {},
) {
  irA(`/resumen${ambito}`);
  const api = apiDoble({ [LICITACIONES]: respuesta });
  render(
    <FichaCierres
      tramo={{ desde: "2027-01-08", hasta: "2027-01-08", de: 8, a: 8, count }}
      dias={[{ dia: 8, fecha: "2027-01-08", count }]}
      tuyas={0}
      enPlazo={183}
      onIr={vi.fn()}
      {...cambios}
    />,
    { wrapper: conAmbito(ambito) },
  );
  return api;
}
const filas = () =>
  within(screen.getByRole("list"))
    .queryAllByRole("link")
    .map((a) => [a.textContent, a.getAttribute("href")]);

describe("la ficha de un día", () => {
  it("lista las de más importe con el órgano como se le conoce, el título para quien no ve y sin inventar importes", async () => {
    const api = montar(12, [200, { items: FILAS }], "?tecnologia=SAP");
    await waitFor(() => expect(filas()).toHaveLength(3));
    expect(filas()).toEqual([
      [
        expect.stringMatching(/^Ayuntamiento de Vigo Soporte del padrón 250.*€$/),
        "/detalle?tecnologia=SAP&lic=S%26C+2026%2F58",
      ],
      ["Universidad de León Licencias ofimáticas —", "/detalle?tecnologia=SAP&lic=EXP-2"],
      // Sin órgano se la conoce por su título, una sola vez. Cero publicado no es «sin publicar».
      [expect.stringMatching(/^Nube híbrida +0\s€$/), "/detalle?tecnologia=SAP&lic=EXP-3"],
    ]);
    expect(screen.getByText("Soporte del padrón")).toHaveClass("sr-only");
    expect(screen.getByText("En 8 días. Las mayores:")).toBeInTheDocument();

    const { searchParams } = new URL(api.llamadas(LICITACIONES)[0].url, "http://api");
    expect(Object.fromEntries(searchParams)).toEqual({
      tecnologia: "SAP",
      solo_abiertas: "true",
      cierre_desde: "2027-01-08",
      cierre_hasta: "2027-01-08",
      sort: "-importe",
      limit: "3",
    });
  });

  it("si no llegan lo dice, y «Reintentar» las vuelve a pedir y deja el foco en el título", async () => {
    const api = montar(1, [500, { detail: "boom" }]);
    expect(await screen.findByText("No se pudieron cargar")).toBeInTheDocument();
    // Lo que sí se sabe sigue ahí.
    expect(screen.getByRole("link", { name: "Verla en Licitaciones" })).toBeInTheDocument();

    api.respuestas[LICITACIONES] = [200, { items: FILAS.slice(1, 2) }];
    const reintentar = screen.getByRole("button", { name: "Reintentar" });
    reintentar.focus();
    fireEvent.click(reintentar);
    await waitFor(() => expect(filas()).toHaveLength(1));
    expect(api.llamadas(LICITACIONES)).toHaveLength(2);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("heading", { name: "1 cierra" })).toHaveFocus();
  });

  it("sin cierres ese día no pide ni ofrece nada", () => {
    const api = montar(0, [200, { items: FILAS }]);
    expect(screen.getByRole("heading", { name: "Ninguna cierra" })).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    expect(api.llamadas(LICITACIONES)).toHaveLength(0);
  });

  it.each([
    [1, 3, 0, "Mañana"],
    [1, 3, 1, "Mañana, 1 es tuya"],
    [2, 4, 2, "En 2 días, 2 son tuyas. Las mayores:"],
  ])("dentro de %i, con %i cierres y %i tuyas, dice «%s»", (dia, count, tuyas, dice) => {
    const fecha = `2027-01-0${dia}`;
    montar(count, [200, { items: [] }], "", { tramo: { desde: fecha, hasta: fecha, de: dia, a: dia, count }, tuyas });
    expect(screen.getByText(dice)).toBeInTheDocument();
  });
});

describe("entre los días con cierres", () => {
  const DIAS = [
    { dia: 1, fecha: "2027-01-01", count: 3 },
    { dia: 4, fecha: "2027-01-04", count: 5 },
    { dia: 8, fecha: "2027-01-08", count: 12 },
    { dia: 9, fecha: "2027-01-09", count: 6 },
    { dia: 12, fecha: "2027-01-12", count: 9 },
    { dia: 20, fecha: "2027-01-20", count: 15 },
  ];
  const TRAMO = { desde: "2027-01-08", hasta: "2027-01-12", de: 8, a: 12, count: 27 };

  it.each([
    ["un día", { ...TRAMO, hasta: "2027-01-08", a: 8, count: 12 }, 9],
    ["varios seguidos", TRAMO, 20],
  ])("desde %s, las flechas van al más próximo de cada lado", (_desde, tramo, siguiente) => {
    const onIr = vi.fn();
    montar(tramo.count, [200, { items: [] }], "", { tramo, dias: DIAS, onIr });
    fireEvent.click(screen.getByRole("button", { name: "Día anterior con cierres" }));
    fireEvent.click(screen.getByRole("button", { name: "Día siguiente con cierres" }));
    expect(onIr.mock.calls).toEqual([[4], [siguiente]]);
  });

  it("varios seguidos se listan sin los de fuera y se abren juntos en Licitaciones, con tu ámbito", () => {
    const api = montar(27, [200, { items: FILAS }], "?tecnologia=SAP", { tramo: TRAMO, dias: DIAS });
    const dias = within(screen.getByRole("list")).getAllByRole("button");
    expect(dias.map((b) => b.textContent)).toEqual(["Viernes 8 12", "Sábado 9 6", "Martes 12 9"]);
    expect(screen.getByRole("link", { name: "Ver las 27 en Licitaciones" })).toHaveAttribute(
      "href",
      "/detalle?tecnologia=SAP&solo_abiertas=true&cierre_desde=2027-01-08&cierre_hasta=2027-01-12",
    );
    // Las mayores son de un día: aquí no se piden.
    expect(api.llamadas(LICITACIONES)).toHaveLength(0);
  });
});
