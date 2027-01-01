/** La tarjeta de al lado del mapa: las cifras de la empresa y, pulsada una provincia, las de ese organismo. */
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { conProveedores } from "@/test/proveedores";
import { pedidas, respuesta, servir } from "@/test/respuesta-api";

import type { AlcanceEmpresa } from "@/app/(dashboard)/competencia/_hooks/use-alcance-empresa";
import { periodoDe } from "@/app/(dashboard)/competencia/_lib/analisis";

import type { CompanyBreakdown, CompanyProfileData } from "../company-profile-types";
import { CompanyTarjeta } from "../company-tarjeta";
import { PERFIL, reparto } from "./perfil-fixture";

const ALCANCE: AlcanceEmpresa = {
  clave: "12m",
  periodo: periodoDe("12m", { rango: { desde: null, hasta: null }, filtrado: false }),
  opciones: [],
  historico: false,
  filtrado: false,
  enfoque: [],
  pedidas: [],
  quitarEnfoque: vi.fn(),
  conAmbito: true,
  scopeQuery: "ccaa=Madrid",
  tecnologia: undefined,
  elegir: vi.fn(),
};

function pintar(cambios: Partial<CompanyProfileData> = {}, organo?: CompanyBreakdown) {
  const onVolver = vi.fn();
  const onVerTodos = vi.fn();
  render(
    <CompanyTarjeta
      empresaId={7}
      profile={{ ...PERFIL, ...cambios }}
      alcance={ALCANCE}
      organo={organo}
      onVolver={onVolver}
      onVerTodos={onVerTodos}
    />,
    { wrapper: conProveedores() },
  );
  return { onVolver, onVerTodos };
}

/** La cifra de un renglón y su nota, juntas. */
const dato = (rotulo: string) => screen.getByText(rotulo).closest("div");

it("da su puesto, la cuota con su denominador y cada cifra con la de un año antes", () => {
  pintar();
  expect(screen.getByText("N.º 6 por importe")).toBeInTheDocument();
  expect(dato("Adjudicado")).toHaveTextContent(/480 mil € ?400 mil € un año antes/);
  expect(dato("Contratos")).toHaveTextContent(/12 ?15 un año antes/);
  expect(dato("Cuota")).toHaveTextContent(/4,5% ?de 9 M €/);
  expect(dato("Baja media")).toHaveTextContent(/14,2% ?9 contratos comparables/);
  expect(dato("Rivales")).toHaveTextContent(/3,4 ofertas ?de media; sin rival, el 25%/);
  // Lo que la API no trae no tiene renglón.
  expect(screen.queryByText("Último")).not.toBeInTheDocument();
  expect(screen.queryByText("Con qué gana, por importe")).not.toBeInTheDocument();
});

it("sin puesto, con pocas bajas o con pocas ofertas lo dice en vez de dar una cifra", () => {
  pintar({
    posicion_mercado: { cuota_pct: null, rank: null, empresas: 0, importe_segmento: 0 },
    totales: { ...PERFIL.totales, comparables: 1, cobertura_ofertas_pct: 12 },
  });
  expect(screen.getByText("Sin posición calculable")).toBeInTheDocument();
  expect(dato("Baja media")).toHaveTextContent(/Pocos datos ?1 contrato comparable$/);
  expect(dato("Rivales")).toHaveTextContent(/Pocos datos ?solo el 12% dice sus ofertas/);
});

const ALCALA = reparto("Ayuntamiento de Alcalá", { contratos: 7 });
const contrato = (licitacion_id: string, organo_contratacion: string) => ({
  licitacion_id,
  titulo: `Contrato ${licitacion_id}`,
  organo_contratacion,
  importe_adjudicado: 50_000,
  fecha_adjudicacion: "2026-03-02",
  n_ofertas_recibidas: 1,
});

it("si los de otro tapan los suyos lo dice, y lleva a la lista completa aunque sean pocos", async () => {
  servir(() => ({ total: 90, limit: 25, offset: 0, items: [contrato("B", "Ayuntamiento de Alcalá de Guadaíra")] }));
  const { onVerTodos } = pintar({}, { ...ALCALA, contratos: 2 });
  expect(await screen.findByText(/se mezclan con los de otros organismos de nombre parecido/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Ver los 2 contratos" }));
  expect(onVerTodos).toHaveBeenCalledWith("Ayuntamiento de Alcalá");
});

it("un organismo enseña sus mayores contratos, y no los de otro de nombre parecido", async () => {
  const api = servir(() => ({
    total: 2,
    limit: 25,
    offset: 0,
    items: [contrato("A", "Ayuntamiento de Alcalá"), contrato("B", "Ayuntamiento de Alcalá de Guadaíra")],
  }));
  const { onVolver, onVerTodos } = pintar({}, ALCALA);

  expect(await screen.findByText("Contrato A")).toBeInTheDocument();
  expect(screen.queryByText("Contrato B")).not.toBeInTheDocument();
  expect(screen.getByText(/fue la única oferta/)).toBeInTheDocument();
  const [peticion] = pedidas(api, "/empresas/7/adjudicaciones");
  const query = new URLSearchParams(peticion.split("?")[1]);
  // Con el mismo ámbito que el resto de la ficha.
  expect([query.get("ccaa"), query.get("organo")]).toEqual(["Madrid", "Ayuntamiento de Alcalá"]);

  fireEvent.click(screen.getByRole("button", { name: "Ver los 7 contratos" }));
  expect(onVerTodos).toHaveBeenCalledWith("Ayuntamiento de Alcalá");
  fireEvent.click(screen.getByRole("button", { name: "Volver a sus cifras" }));
  expect(onVolver).toHaveBeenCalledOnce();
});

it("si sus contratos no cargan lo dice, y se puede volver", async () => {
  servir(() => respuesta(500, { detail: "caído" }));
  pintar({}, ALCALA);
  expect(await screen.findByText("No se pudieron cargar sus contratos")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Volver a sus cifras" })).toBeInTheDocument();
});
