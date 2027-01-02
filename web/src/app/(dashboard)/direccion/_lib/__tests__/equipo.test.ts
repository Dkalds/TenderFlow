/** El reparto del equipo: qué bloque se dibuja, cuál se propone mover y qué se dice de cada quien. */
import { describe, expect, it } from "vitest";

import {
  ALTO_MINIMO,
  bloqueInicial,
  bloquesDe,
  cabe,
  cierra,
  columnasDe,
  estadoDe,
  fraseEquipo,
  horasDelDibujo,
  nombreBloque,
  type Oferta,
  type Persona,
  type Proxima,
} from "../equipo";

const oferta = (pursuit_id: number, horas: number, dias = 10): Oferta => ({
  pursuit_id,
  version: 1,
  titulo: `Oferta ${pursuit_id}`,
  cliente: `Cliente ${pursuit_id}`,
  horas,
  dias,
  cierre: "2026-10-20",
  tareas: [pursuit_id],
  caben_en: [],
  faltarian: 0,
});
let id = 0;
const persona = (nombre: string, disponibles: number | null, horas: number[] = []): Persona => {
  const ofertas = horas.map((h) => oferta(++id, h));
  const comprometidas = horas.reduce((a, b) => a + b, 0);
  return {
    user_id: ++id,
    nombre,
    disponibles,
    comprometidas,
    libres: disponibles == null ? null : disponibles - comprometidas,
    ofertas: ofertas.map((suya) => ({
      ...suya,
      faltarian: Math.max(0, comprometidas - suya.horas - (disponibles ?? Infinity)),
    })),
  };
};
/** Caben en el mes, pero cierran antes de que dé tiempo. */
const noLlega = (nombre: string, horas: number, faltan: number) => ({
  ...persona(nombre, 160, [horas]),
  libres: -faltan,
});
/** Sin plazos de por medio, a cada quien le cabe lo que no pase de sus horas libres. */
const proxima = (personas: Persona[], sin_asignar: Oferta[] = []): Proxima => {
  for (const suya of [...personas.flatMap(({ ofertas }) => ofertas), ...sin_asignar])
    suya.caben_en = personas.filter(({ libres }) => (libres ?? -1) >= suya.horas).map(({ user_id }) => user_id);
  return { semanas: 4, hasta: "2026-11-08", personas, sin_asignar, sin_horas: 0, sin_fecha: 0 };
};

describe("el dibujo", () => {
  it("todos a la misma escala, y lo que sobra por arriba también cabe", () => {
    const columnas = columnasDe(proxima([persona("Ana", 100, [150]), persona("Hugo", 140)]));
    expect(horasDelDibujo(columnas)).toBe(150);
    expect(horasDelDibujo(columnasDe(proxima([persona("Ana", null, [10])])))).toBe(120);
  });

  it("junta las que no se podrían pulsar, con sus horas y el cierre más próximo; una sola se queda con su nombre", () => {
    const [ana] = columnasDe(proxima([persona("Ana", 200, [100, 5, 8])]));
    ana.ofertas[2].dias = 2;
    const bloques = bloquesDe(ana, 200);
    expect(bloques.map((b) => [nombreBloque(b), b.horas, b.dias])).toEqual([
      [`Cliente ${ana.ofertas[0].pursuit_id}`, 100, 10],
      ["Otras 2", 13, 2],
    ]);
    const [sola] = bloquesDe({ ...ana, ofertas: [oferta(1, 5)] }, 200);
    expect([nombreBloque(sola), sola.alto]).toEqual(["Cliente 1", ALTO_MINIMO]);
  });
});

describe("la oferta que se propone mover", () => {
  const elegida = (p: Proxima) => {
    const columnas = columnasDe(p);
    const total = horasDelDibujo(columnas);
    const clave = bloqueInicial(columnas, p.personas, total);
    return columnas.flatMap((c) => bloquesDe(c, total)).find((b) => b.clave === clave)?.horas;
  };

  it("primero lo que no lleva nadie; después, de quien va más pasado, lo justo para que deje de estarlo", () => {
    const ana = persona("Ana", 100, [90, 48, 20]);
    const libre = persona("Irene", 100);
    expect(elegida(proxima([persona("Luis", 40, [60]), ana, libre], [oferta(99, 30)]))).toBe(30);
    // Le sobran 58: la de 90 es la única que lo arregla.
    expect(elegida(proxima([persona("Luis", 40, [60]), ana, libre]))).toBe(90);
    // Si esa no cabe en nadie, la mayor que quepa.
    expect(elegida(proxima([ana, persona("Irene", 50)]))).toBe(48);
  });

  it("si el apuro es de plazo, la que lo quita y no otra más pequeña que cierra después", () => {
    const ana = { ...persona("Ana", 160, [60, 30]), libres: -20 };
    ana.ofertas[1].faltarian = 20;
    expect(elegida(proxima([ana, persona("Irene", 240)]))).toBe(60);
    // Aunque nadie más pueda con ella: mover la otra no arregla nada.
    expect(elegida(proxima([ana, persona("Irene", 40)]))).toBe(60);
  });

  it("varias pequeñas juntas no quitan la suma de lo que quita cada una", () => {
    const ana = { ...persona("Ana", 40, [12, 8, 8]), libres: -16 };
    const [grande, ...pequenas] = ana.ofertas;
    grande.faltarian = 4;
    for (const pequena of pequenas) pequena.faltarian = 8;
    expect(elegida(proxima([ana, persona("Luis", 160)]))).toBe(12);
  });

  it("si nada cabe en nadie propone igualmente la primera, y sin ofertas no propone nada", () => {
    expect(elegida(proxima([persona("Ana", 10, [90, 80])]))).toBe(90);
    expect(elegida(proxima([persona("Ana", 10)]))).toBeUndefined();
  });

  it("a quién le cabe lo dice el backend: tener horas libres no basta si no llega al plazo", () => {
    const [ana, irene] = [persona("Ana", 100, [60, 5, 5]), persona("Irene", 100)];
    const [columna] = columnasDe(proxima([ana, irene]));
    const [grande, pequenas] = bloquesDe(columna, 100);
    expect([cabe(irene, grande), cabe(irene, pequenas)]).toEqual([true, true]);
    ana.ofertas[0].caben_en = [];
    ana.ofertas[2].caben_en = [];
    expect([cabe(irene, grande), cabe(irene, pequenas)]).toEqual([false, false]);
    // Una sola puede cerrar después de estas semanas: manda el backend, no las horas libres de ahora.
    ana.ofertas[0].caben_en = [irene.user_id];
    expect(cabe({ ...irene, libres: 30 }, grande)).toBe(true);
    // Cada una por separado sí, pero no las dos.
    ana.ofertas[2].caben_en = [irene.user_id];
    expect(cabe({ ...irene, libres: 8 }, pequenas)).toBe(false);
  });
});

describe("lo que se dice", () => {
  it.each([
    [[persona("Ana", 100, [148]), persona("Hugo", 140)], "A Ana le sobran 48 horas de trabajo. Hugo está libre."],
    [[persona("Ana", 100, [101])], "A Ana le sobra 1 hora de trabajo."],
    [[persona("Marta", 100, [112]), persona("Ana", 100, [148])], "A Ana le sobran 48 horas de trabajo y a Marta, 12."],
    [[persona("Marta", 10, [11]), persona("Ana", 10, [11])], "A Marta le sobra 1 hora de trabajo y a Ana, 1."],
    [[noLlega("Ana", 60, 20)], "A Ana le faltan 20 horas antes del plazo."],
    [[noLlega("Ana", 60, 1)], "A Ana le falta 1 hora antes del plazo."],
    [[noLlega("Ana", 60, 20), persona("Luis", 10, [15])], "A Ana y a Luis no les da tiempo a todo."],
    [["A", "B", "C"].map((nombre) => persona(nombre, 10, [20])), "Tres personas tienen más trabajo del que les cabe."],
    [
      [persona("Ana", 100, [50]), persona("Irene", 9), persona("Hugo", 9)],
      "Nadie va pasado. Irene y Hugo están libres.",
    ],
    [
      [persona("Ana", 9, [9]), ...["A", "B", "C", "D"].map((nombre) => persona(nombre, 9))],
      "Nadie va pasado. Hay cuatro personas libres.",
    ],
    [[persona("Ana", null, [50])], "Falta saber cuántas horas tiene cada persona."],
    [[persona("Ana", 100)], "No hay trabajo de ofertas en las próximas 4 semanas."],
    [[persona("Ana", null)], "Aún no hay horas que repartir."],
  ])("caso %#", (personas, frase) => {
    expect(fraseEquipo(proxima(personas))).toBe(frase);
  });

  it("avisa de lo que no lleva nadie", () => {
    const ana = persona("Ana", 100, [50]);
    expect(fraseEquipo(proxima([ana], [oferta(1, 5)]))).toBe("Nadie va pasado. Una oferta no la lleva nadie.");
    expect(fraseEquipo(proxima([ana], [oferta(1, 5), oferta(2, 5)]))).toBe(
      "Nadie va pasado. Dos ofertas no las lleva nadie.",
    );
  });

  it("el estado de cada quien no confunde a quien no está con quien está libre", () => {
    const estados = [
      persona("A", 100, [148]),
      persona("B", 100, [100]),
      persona("C", 100, [80]),
      persona("D", 100),
      persona("E", 0),
      persona("F", null, [10]),
    ].map(estadoDe);
    expect(estados).toEqual(["48 h de más", "Al completo", "20 h libres", "Libre", "No está", "Faltan sus horas"]);
    // Le caben en el mes, pero no antes de que cierre: el cubo no rebosa y se dice por qué.
    expect(estadoDe(noLlega("G", 60, 20))).toBe("Faltan 20 h antes del plazo");
    expect(estadoDe(columnasDe(proxima([], [oferta(1, 5)]))[0])).toBe("1 oferta");
    expect([0, 1, 5].map(cierra)).toEqual(["hoy", "mañana", "en 5 días"]);
  });
});
