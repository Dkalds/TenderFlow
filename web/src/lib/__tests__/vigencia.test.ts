/** CU-30 — cómo se dice hasta cuándo vale un documento: el estado lo calcula el servidor. */
import { expect, it } from "vitest";
import { estadoDeVigencia } from "@/lib/vigencia";

const PRONTO = { estado: "caduca_pronto", vigente_hasta: "2026-11-01", dias_restantes: 20 } as const;

it("dice cada estado con su fecha", () => {
  const caducado = estadoDeVigencia({ estado: "caducado", vigente_hasta: "2026-10-09", dias_restantes: -3 });
  expect(caducado.texto).toMatch(/^Caducado el /);
  expect(caducado.tono).toBe("destructive");
  expect(estadoDeVigencia({ estado: "vigente", vigente_hasta: "2027-11-16", dias_restantes: 400 }).texto).toMatch(
    /^Vigente hasta el /,
  );
  expect(estadoDeVigencia({ estado: "sin_caducidad", vigente_hasta: null, dias_restantes: null }).texto).toBe(
    "Sin caducidad declarada",
  );
});

it("dice «hoy» y «mañana» en vez de cero y un días", () => {
  expect(estadoDeVigencia(PRONTO).texto).toBe("Caduca en 20 días");
  expect(estadoDeVigencia({ ...PRONTO, dias_restantes: 0 }).texto).toBe("Caduca hoy");
  expect(estadoDeVigencia({ ...PRONTO, dias_restantes: 1 }).texto).toBe("Caduca mañana");
});
