import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { PursuitCard } from "@/components/pursuits/pursuit-card";
import type { Pursuit } from "@/hooks/use-pursuits";
import { diaISOEnDias } from "@/lib/utils";
import { conProveedores } from "@/test/proveedores";

/** Un plazo a `dias` de hoy, a mediodía, contando el hoy de Madrid como la tarjeta. */
const dentroDe = (dias: number) => `${diaISOEnDias(dias)}T12:00:00Z`;

function montar(cambios: Partial<Pursuit>) {
  const pursuit = {
    id: 1,
    licitacion_id: "EXP-1",
    tender_deadline: dentroDe(10),
    status: "identified",
    ...cambios,
  } as Pursuit;
  render(<PursuitCard pursuit={pursuit} />, { wrapper: conProveedores() });
  return screen.getByRole("article");
}

describe("PursuitCard: el importe dice qué es", () => {
  it("con oferta, la oferta, aunque se sepa el de licitación", () => {
    const tarjeta = montar({ offer_price_eur: 90_000, tender_importe: 120_000 });
    expect(tarjeta).toHaveTextContent(/90.*oferta/);
    expect(tarjeta).not.toHaveTextContent("licitación");
  });

  it("sin oferta, el de licitación", () => {
    expect(montar({ tender_importe: 120_000 })).toHaveTextContent(/120.*licitación/);
  });

  it("sin ninguno de los dos lo dice, en vez de pedir una oferta", () => {
    expect(montar({})).toHaveTextContent("Sin importe publicado");
  });

  it("cerrada sin importe, enseña la causa", () => {
    const tarjeta = montar({ status: "lost", tender_importe: 120_000 });
    expect(tarjeta).toHaveTextContent("Sin motivo");
    expect(tarjeta).toHaveTextContent("Perdida");
    expect(tarjeta).not.toHaveTextContent("Cierra");
  });
});

describe("PursuitCard: la primera línea", () => {
  it.each([
    [10, "Cierra en 10 días"],
    [1, "Cierra mañana"],
    [0, "Cierra hoy"],
    [-1, "Venció ayer"],
    [-5, "Venció hace 5 días"],
  ])("a %i días dice «%s»", (dias, texto) => {
    expect(montar({ tender_deadline: diaISOEnDias(dias) }).firstElementChild).toHaveTextContent(texto);
  });

  it("sin fecha límite lo dice", () => {
    expect(montar({ tender_deadline: null })).toHaveTextContent("Sin fecha límite");
  });

  it("entregada, no cuenta un plazo que ya no pide nada", () => {
    const submitted_at = "2026-10-03T10:00:00Z";
    const tarjeta = montar({ status: "submitted", tender_deadline: dentroDe(-5), submitted_at });
    expect(tarjeta).toHaveTextContent("Entregada el");
    expect(tarjeta).not.toHaveTextContent(/Venció|Cierra/);
  });

  it("entregada y con estimación, la da como intervalo y no como fecha", () => {
    const tarjeta = montar({
      status: "submitted",
      expected_award: { metodo: "estimacion", fecha: "2027-02-10", p25: "2027-01-20", p75: "2027-03-05", n: 14 },
    } as Partial<Pursuit>);
    expect(tarjeta).toHaveTextContent(/Adjudicación prevista entre .* y .*2027/);
  });
});

it.each([
  [-2, "hace 2 días"],
  [-1, "ayer"],
  [0, "hoy"],
  [1, "mañana"],
  [5, "en 5 días"],
])("la próxima acción va entera y, a %i días, dice «%s»", (dias, cuando) => {
  const accion = "Pedir al órgano el pliego técnico completo y sus anexos";
  montar({ next_action: accion, next_action_due: dentroDe(dias) });
  expect(screen.getByText(accion)).not.toHaveClass("truncate");
  expect(screen.getByText(cuando)).toBeInTheDocument();
});
