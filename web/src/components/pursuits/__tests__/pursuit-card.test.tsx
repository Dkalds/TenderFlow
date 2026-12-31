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
    tender_title: "Soporte SAP",
    tender_organo: "Ayuntamiento",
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
    expect(tarjeta).toHaveTextContent(/90.*de oferta/);
    expect(tarjeta).not.toHaveTextContent("de licitación");
  });

  it("sin oferta, el de licitación", () => {
    expect(montar({ tender_importe: 120_000 })).toHaveTextContent(/120.*de licitación/);
  });

  it("sin ninguno de los dos lo dice, en vez de pedir una oferta", () => {
    expect(montar({})).toHaveTextContent("Sin importe");
  });

  it("ganada, lo adjudicado y no lo que se ofertó", () => {
    const tarjeta = montar({ status: "won", awarded_amount_eur: 80_000, offer_price_eur: 90_000 });
    expect(tarjeta).toHaveTextContent(/80.*adjudicado/);
    expect(tarjeta).not.toHaveTextContent("Sin motivo");
  });

  it("perdida, dice cómo acabó y que falta la causa, y no un plazo", () => {
    const tarjeta = montar({ status: "lost", closed_at: "2026-09-10T10:00:00Z" });
    expect(tarjeta).toHaveTextContent("Perdida");
    expect(tarjeta).toHaveTextContent("Sin motivo");
    expect(tarjeta).toHaveTextContent("Cerrada el");
    expect(tarjeta).not.toHaveTextContent("Cierra");
  });
});

describe("PursuitCard: la fecha", () => {
  it.each([
    [10, "Cierra en 10 días"],
    [1, "Cierra mañana"],
    [0, "Cierra hoy"],
    [-1, "Venció ayer"],
    [-5, "Venció hace 5 días"],
  ])("a %i días dice «%s»", (dias, texto) => {
    expect(montar({ tender_deadline: diaISOEnDias(dias) })).toHaveTextContent(texto);
  });

  it("sin fecha límite lo dice", () => {
    expect(montar({ tender_deadline: null })).toHaveTextContent("Sin fecha límite");
  });

  it("entregada, cuenta los días que lleva esperando y no un plazo que ya no pide nada", () => {
    const tarjeta = montar({ status: "submitted", tender_deadline: dentroDe(-5), submitted_at: dentroDe(-3) });
    expect(tarjeta).toHaveTextContent("Entregada hace 3 días");
    expect(tarjeta).not.toHaveTextContent(/Venció|Cierra/);
  });
});

it("es un solo enlace a la ficha: primero de quién es y después qué es", () => {
  montar({});
  expect(screen.getByRole("link", { name: "Ayuntamiento Soporte SAP" })).toHaveAttribute("href", "/oportunidades/1");
});

it.each([
  ["Licencias", "Lote 3 · Licencias"],
  [null, "Lote 3 · Soporte SAP"],
])("un lote dice cuál es y de qué: con título propio %s", (lote_titulo, texto) => {
  montar({ lote_id: 7, lote_numero: "3", lote_titulo });
  expect(screen.getByRole("link")).toHaveTextContent(texto);
});

it("la próxima acción solo se reclama cuando ya pasó su fecha", () => {
  const next_action = "Pedir al órgano el pliego técnico completo y sus anexos";
  expect(montar({ next_action, next_action_due: dentroDe(-2) })).toHaveTextContent(`${next_action}, hace 2 días`);
});

it.each([0, 5])("la próxima acción a %i días no ocupa sitio en la tarjeta", (dias) => {
  expect(montar({ next_action: "Convocar comité", next_action_due: dentroDe(dias) })).not.toHaveTextContent(
    "Convocar comité",
  );
});
