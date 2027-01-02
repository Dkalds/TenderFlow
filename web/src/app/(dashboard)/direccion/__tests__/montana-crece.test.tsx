/** La montaña de Resultado: al cargar y al cambiar de año se pinta en su sitio, y al ganar un contrato sube hasta él. */
import { act, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { conProveedores } from "@/test/proveedores";
import { servir } from "@/test/respuesta-api";
import { CumbreDireccion } from "../_components/cumbre/cumbre-direccion";

const contrato = (pursuit_id: number, cliente: string, importe_eur: number, fecha: string) => ({
  pursuit_id,
  titulo: cliente,
  cliente,
  importe_eur,
  fecha,
});
const RENFE = contrato(1, "Renfe", 300_000, "2026-03-01");
const AENA = contrato(2, "Aena", 100_000, "2026-10-01");

const vista = (ganadas: (typeof RENFE)[], anio = 2026) => (
  <CumbreDireccion
    cumbre={{
      hoy: `${anio}-10-15`,
      ganadas,
      presentadas: [],
      presentadas_despues: 0,
      presentadas_sin_importe: 0,
      fin_previsto_eur: 0,
    }}
    objetivo={{
      anio,
      objetivo_eur: 800_000,
      ganado_eur: ganadas.reduce((total, c) => total + c.importe_eur, 0),
      ganadas_sin_importe: 0,
      previsto_eur: 0,
    }}
    organizationId={21}
    pendientes={{ total: 0 }}
  />
);
/** Lo que mide el estrato de ese cliente, en píxeles de escritorio. */
const estrato = (cliente: string) =>
  Number(/([\d.]+)px\)/.exec(screen.getByText(new RegExp(`^${cliente} [\\d.]+\\s€,`)).closest("li")!.style.height)![1]);

let cuadros: FrameRequestCallback[];
const pasar = (ahora: number) => act(async () => cuadros.splice(0).forEach((cuadro) => cuadro(ahora)));

beforeEach(() => {
  cuadros = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((cuadro) => cuadros.push(cuadro));
  servir(() => ({ items: [] }));
});

it("el contrato recién ganado asoma por la cima y crece; los de debajo no se mueven", async () => {
  const { rerender } = render(vista([RENFE]), { wrapper: conProveedores() });
  const antes = estrato("Renfe");
  expect(cuadros).toHaveLength(0);

  rerender(vista([RENFE, AENA]));
  expect(estrato("Aena")).toBe(0);
  await pasar(0);
  await pasar(350);
  const aMedias = estrato("Aena");
  await pasar(700);
  expect(aMedias).toBeGreaterThan(0);
  expect(estrato("Aena")).toBeGreaterThan(aMedias);
  expect(estrato("Aena")).toBeCloseTo(antes / 3, 0);
  expect(estrato("Renfe")).toBe(antes);
});

it("otro año es otra montaña: no crece desde la que se estaba viendo", () => {
  const { rerender } = render(vista([RENFE]), { wrapper: conProveedores() });
  rerender(vista([contrato(3, "Sanidad", 700_000, "2025-05-01")], 2025));
  expect(estrato("Sanidad")).toBeGreaterThan(0);
  expect(cuadros).toHaveLength(0);
});
