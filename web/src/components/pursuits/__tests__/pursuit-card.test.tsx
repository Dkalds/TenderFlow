import { afterEach, describe, expect, it } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { PursuitCard } from "@/components/pursuits/pursuit-card";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Pursuit } from "@/hooks/use-pursuits";
import { diaISOEnDias } from "@/lib/utils";

/** Un plazo a `dias` de hoy, a mediodía, contando el hoy de Madrid como la tarjeta. */
function dentroDe(dias: number): string {
  return `${diaISOEnDias(dias)}T12:00:00Z`;
}

function montar(cambios: Partial<Pursuit>) {
  const pursuit = {
    id: 1,
    licitacion_id: "EXP-1",
    tender_title: "Soporte SAP",
    tender_organo: "Ayuntamiento de Madrid",
    tender_deadline: dentroDe(10),
    status: "identified",
    offer_price_eur: null,
    tender_importe: null,
    awarded_amount_eur: null,
    comments_count: 0,
    ...cambios,
  } as unknown as Pursuit;
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <PursuitCard pursuit={pursuit} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return screen.getByRole("article");
}

afterEach(cleanup);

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
    const tarjeta = montar({
      status: "submitted",
      tender_deadline: dentroDe(-5),
      submitted_at: "2026-10-03T10:00:00Z",
    });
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
