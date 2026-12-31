/** Las fechas publicadas y los cambios del expediente, en una sola línea de tiempo con «hoy» en su sitio. */
import { describe, expect, it } from "vitest";

import { cambioLegible, detalleDelEvento, pasosDelExpediente } from "@/components/ficha/ficha-cronologia";
import type { EventoDeLicitacion } from "@/hooks/use-eventos-licitacion";

const HOY = new Date("2026-12-31T09:00:00Z");
const FECHAS = { fecha_publicacion: "2026-12-16", fecha_limite: "2027-01-29", fecha_inicio: null, fecha_fin: null };

const evento = (fecha: string | null, tipo: string, extra: Partial<EventoDeLicitacion> = {}) =>
  ({
    fecha,
    tipo,
    campo: null,
    valor_antes: null,
    valor_despues: null,
    importe_delta: null,
    detalle: null,
    ...extra,
  }) as EventoDeLicitacion;

const nombres = (...args: Parameters<typeof pasosDelExpediente>) =>
  pasosDelExpediente(...args).map((paso) => (paso.tipo === "hito" ? paso.hito.clave : paso.evento.tipo));

describe("pasosDelExpediente", () => {
  it("intercala los cambios con las fechas y pone «hoy» entre lo ocurrido y lo que viene", () => {
    const eventos = [evento("2026-12-23", "prorroga"), evento("2026-12-18", "cambio_estado")];
    expect(nombres(FECHAS, eventos, HOY)).toEqual(["publicacion", "cambio_estado", "prorroga", "hoy", "limite"]);
  });

  it("no repite la publicación si el evento es del mismo día", () => {
    const eventos = [evento("2026-12-16T10:00:00Z", "publicacion"), evento("2026-12-20", "publicacion")];
    expect(nombres(FECHAS, eventos, HOY)).toEqual(["publicacion", "publicacion", "hoy", "limite"]);
  });

  it("un evento sin fecha no se pierde: va al principio", () => {
    expect(nombres(FECHAS, [evento(null, "anulacion")], HOY)[0]).toBe("anulacion");
  });

  it("sin fechas ni eventos no hay línea, tampoco «hoy» suelto", () => {
    const nada = { fecha_publicacion: null, fecha_limite: null, fecha_inicio: null, fecha_fin: null };
    expect(pasosDelExpediente(nada, [], HOY)).toEqual([]);
  });
});

describe("cambioLegible", () => {
  it.each([
    ["estado", "PRE", "PUB", null, ["Estado", "Anuncio previo", "Publicada"]],
    ["duracion_valor", "24.0", "36.0", "MON", ["Duración", "24 meses", "36 meses"]],
    ["fecha_fin", "2027-01-01", "2028-01-01", null, ["Fin", "1 ene 2027", "1 ene 2028"]],
    ["otro", "a", "b", null, ["otro", "a", "b"]],
  ])("lee «%s» en su unidad", (campo, valor_antes, valor_despues, unidad, [nombre, antes, despues]) => {
    const cambio = cambioLegible(evento(null, "modificacion", { campo, valor_antes, valor_despues }), unidad);
    expect(cambio).toEqual({ campo: nombre, antes, despues });
  });
});

it("el detalle no repite el título ni el cambio que ya se lee arriba", () => {
  const cambio = { campo: "importe", valor_antes: "100", valor_despues: "120" };
  const detalle = (texto: string) => detalleDelEvento(evento(null, "modificacion", { ...cambio, detalle: texto }), "T");
  expect(detalle("T")).toBeNull();
  expect(detalle("importe 100 → 120")).toBeNull();
  expect(detalle("Por ampliación del alcance")).toBe("Por ampliación del alcance");
});
