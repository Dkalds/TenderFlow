import { describe, expect, it } from "vitest";
import { aLicitaciones, delPlazo, filasDe } from "../cerradas";
import { aFila } from "../filtros";
import { fila, fueraDePlazo, HOY, licitacion } from "./fixtures";

describe("las que llegan por columnas", () => {
  it("cada una recupera sus textos, sus listas y sus cifras, y lo que no traía sigue sin estar", () => {
    const datos = [
      licitacion({
        id_externo: "1",
        expediente: "EXP/1",
        estado: "RES",
        ccaa: "Aragón",
        importe: 1000,
        adjudicatarios: ["Uno", "Dos"],
        pyme: false,
        certificaciones: [],
      }),
      licitacion({ id_externo: "2", estado: "ADJ", ccaa: "Aragón", adjudicatarios: ["Dos"], n_ofertas: 0 }),
    ];
    const [una, otra] = aLicitaciones(fueraDePlazo(datos));
    expect(una).toMatchObject({ ...datos[0], provincia: null });
    // Sin expediente, lo que lo identifica: es lo que se enseña y lo que se exporta.
    expect(otra).toMatchObject({ ...datos[1], expediente: "2", importe: null, pyme: null, certificaciones: null });
  });

  it("montadas de trozo en trozo son las mismas, en su orden y sin dejar parada la página", async () => {
    const datos = fueraDePlazo(Array.from({ length: 5_001 }, (_, i) => licitacion({ id_externo: `${i}`, importe: i })));
    let montando = true;
    let turnos = 0;
    const mirar = () => montando && (turnos++, setTimeout(mirar));
    setTimeout(mirar);
    const filas = await filasDe(datos);
    montando = false;
    expect(filas).toEqual(aLicitaciones(datos).map((lic) => aFila(lic)));
    expect(turnos).toBeGreaterThan(1);
  });
});

describe("las del plazo que se pide", () => {
  const abierta = fila("a", { fecha_limite: "2027-01-05T13:00:00Z", score: 80 });
  // Hoy, a una hora que ya pasó.
  const recien = fila("r", { fecha_limite: "2026-12-31T08:00:00Z" });
  const enPlazo = { filas: [abierta, recien], abiertas: [abierta] };
  const fuera = [
    // La misma, en las dos respuestas: sin su Score ni su hora.
    fila("a", { fecha_limite: "2027-01-05" }),
    fila("v", { fecha_limite: "2026-12-30" }),
    fila("h", { fecha_limite: "2026-12-31" }),
    fila("s", { fecha_limite: null, estado: "EV" }),
    fila("p", { fecha_limite: null }),
    fila("n", { fecha_limite: "2027-02-01", estado: "ANUL" }),
  ];
  const son = (plazo: Parameters<typeof delPlazo>[0]) => delPlazo(plazo, enPlazo, fuera, HOY).map(({ id }) => id);

  it("cada una sale una vez, y la de «en plazo» manda", () => {
    expect(son("todas")).toEqual(["a", "r", "v", "h", "s", "p", "n"]);
    expect(delPlazo("todas", enPlazo, fuera, HOY)[0]).toBe(abierta);
  });

  it("cerradas son las que lo dicen, las de un día que pasó y la que ha cerrado hace un rato", () => {
    // La de hoy sin hora aún puede estar abierta; la que no dice cuándo cierra, tampoco se sabe.
    expect(son("cerradas")).toEqual(["r", "v", "s", "n"]);
    expect(son("abiertas")).toEqual(["a"]);
  });

  it("una fila montada desde las columnas se filtra como las demás", () => {
    const [lic] = aLicitaciones(fueraDePlazo([licitacion({ id_externo: "1", ccaa: "Aragón", pyme: true })]));
    expect(aFila(lic).valores).toMatchObject({ ccaa: ["Aragón"], pyme: ["si"] });
  });
});
