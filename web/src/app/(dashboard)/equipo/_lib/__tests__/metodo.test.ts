/** Las cuentas de Equipo › Método: qué dice la banda y cuándo caería cada tarea. */
import { describe, expect, it } from "vitest";
import type { OfertaPulso } from "../personas";
import {
  caeEn,
  contarAnio,
  contarInforme,
  explicarEstado,
  fasesParaGuardar,
  fraseDecision,
  fraseFases,
  fraseResumen,
  fraseTareas,
  nombresDe,
  ofertaDeEjemplo,
  partes,
} from "../metodo";

const oferta = (id: number, organo: string, total: number | null, pasa = false) => ({
  pursuit_id: id,
  titulo: `Expediente ${id}`,
  organo,
  total,
  pasa,
  criterios_puntuados: total == null ? 0 : 5,
});
const efecto = (...ofertas: ReturnType<typeof oferta>[]) => ({
  umbral: 3,
  ofertas,
  puntuadas: ofertas.filter(({ total }) => total != null).length,
  pasan: ofertas.filter(({ pasa }) => pasa).length,
  truncado: false,
});

describe("¿vas a por ella?", () => {
  it("los pesos son relativos, y sin ninguno nadie se lleva nada", () => {
    expect(partes({ encaje: 2, riesgo: 6 })).toEqual({ encaje: 0.25, riesgo: 0.75 });
    expect(partes({ encaje: 0, riesgo: 0 })).toEqual({ encaje: 0, riesgo: 0 });
  });

  it.each([
    ["Ahora no tienes ninguna por decidir.", efecto()],
    ["Ninguna está puntuada.", efecto(oferta(1, "A", null), oferta(2, "B", null))],
    ["2 de 3 pasarían hoy el corte.", efecto(oferta(1, "A", 4, true), oferta(2, "B", 3, true), oferta(3, "C", 2))],
    ["1 de 2 pasaría hoy el corte.", efecto(oferta(1, "A", 4, true), oferta(2, "B", 2), oferta(3, "C", null))],
  ])("%s", (frase, dato) => {
    expect(fraseDecision(dato).segunda).toBe(frase);
  });

  it("dos ofertas del mismo órgano se nombran por su título: si no, serían la misma fila", () => {
    expect(nombresDe([oferta(1, "Metro", 3), oferta(2, "Metro", 2), oferta(3, "Osakidetza", 2)])).toEqual({
      1: "Expediente 1",
      2: "Expediente 2",
      3: "Osakidetza",
    });
  });
});

describe("¿qué hay que hacer?", () => {
  const pulso = (organo: string, plazo: string | null, status = "preparing") =>
    ({ organo, titulo: organo, plazo, status }) as OfertaPulso;
  const TAREAS = [
    { titulo: "Leer el pliego entero", dias_antes_limite: 20 },
    { titulo: "Subir a la plataforma", dias_antes_limite: 1 },
  ];

  it("una tarea cae en su día, también al cruzar el año, y avisa si es fin de semana", () => {
    // El 27 de enero de 2027 es miércoles.
    expect(caeEn("2027-01-27", 4)).toEqual({ semana: "sábado", dia: "23 ene", festivo: true });
    expect(caeEn("2027-01-02", 2)).toEqual({ semana: "jueves", dia: "31 dic", festivo: false });
  });

  it("el ejemplo es la primera que cierra dejando sitio a todas las tareas", () => {
    const ofertas = [pulso("Pronto", "2027-01-05"), pulso("Lejos", "2027-03-01"), pulso("Justa", "2027-01-21")];
    expect(ofertaDeEjemplo(ofertas, TAREAS, "2027-01-01")).toEqual({ nombre: "Justa", plazo: "2027-01-21" });
    // Si a ninguna le caben todas, la que cierra más tarde.
    expect(ofertaDeEjemplo(ofertas.slice(0, 1), TAREAS, "2027-01-01")?.nombre).toBe("Pronto");
    // Ni vencidas, ni sin plazo, ni ya presentadas.
    const inutiles = [
      pulso("Vencida", "2026-12-01"),
      pulso("Sin plazo", null),
      pulso("Fuera", "2027-02-01", "submitted"),
    ];
    expect(ofertaDeEjemplo(inutiles, TAREAS, "2027-01-01")).toBeNull();
  });

  it("la frase nombra la que cae en fin de semana; sin ejemplo, no se inventa un día", () => {
    const ejemplo = (plazo: string) => ({ nombre: "Metro", plazo });
    expect(fraseTareas(TAREAS, ejemplo("2027-01-29"))).toEqual({
      segunda: "Leer el pliego entero cae en sábado.",
      espera: true,
    });
    expect(fraseTareas(TAREAS, ejemplo("2027-01-27")).segunda).toBe("Ninguna tarea cae en fin de semana.");
    expect(fraseTareas(TAREAS, null).segunda).toBe("Empieza 20 días antes de entregar.");
    expect(fraseTareas([{ titulo: "Firmar", dias_antes_limite: 1 }], null).segunda).toBe(
      "Empieza un día antes de entregar.",
    );
    expect(fraseTareas([], ejemplo("2027-01-29")).segunda).toBe("Cada una empieza con la lista en blanco.");
  });
});

describe("¿cuánto cuenta?", () => {
  it("lo que se cuenta es cada importe por el porcentaje de su fase", () => {
    const frase = fraseFases({ preparing: 100_000, submitted: 200_000 }, { preparing: 50, submitted: 60 });
    expect(frase.segunda.replace(/\s/g, " ")).toBe("De 300 mil € en juego, cuenta con 170 mil €.");
    expect(fraseFases({}, { preparing: 50 }).segunda).toBe("Ahora no hay importes que contar.");
  });

  it("solo se mandan las fases tocadas, y la que vuelve a su valor de serie se suelta", () => {
    const deSerie = { identified: 10, preparing: 50, submitted: 60 };
    const antes = { ...deSerie, preparing: 70 };
    // Otra persona dejó «identified» en 5 mientras se editaba: se respeta.
    expect(
      fasesParaGuardar({ preparing: 70, identified: 5 }, antes, { ...antes, preparing: 50, submitted: 75 }, deSerie),
    ).toEqual({ identified: 5, submitted: 75 });
  });
});

describe("¿quién se entera?", () => {
  const programacion = { activo: true, dia_semana: 0, hora_utc: 7, destinatarios: null as string[] | null };

  it("sin lista propia cuenta a quienes administran; apagado, a nadie", () => {
    expect(fraseResumen(programacion, 3).segunda).toBe("3 personas reciben el resumen.");
    expect(fraseResumen({ ...programacion, destinatarios: ["a@x.es"] }, 3).segunda).toBe(
      "Una persona recibe el resumen.",
    );
    expect(fraseResumen({ ...programacion, activo: false }, 3).segunda).toBe("Nadie recibe el resumen de la semana.");
    // Sin haber leído el equipo no se sabe cuántas son, y «nadie» sería mentira.
    expect(fraseResumen(programacion, undefined).segunda).toBe("Lo reciben quienes administran.");
  });

  it("cuenta lo que hay y calla lo que está a cero", () => {
    const vista = {
      organization_id: 7,
      abiertas: 9,
      vencen: 1,
      dias_vencimiento: 14,
      nuevas: 0,
      ganadas: 1,
      importe_ganado: 210_000,
      perdidas: 0,
      desiertas: 0,
      presentadas_sin_resultado: 2,
      anio: 2026,
      objetivo_eur: null,
      ganado_anio_eur: 0,
      ganadas_sin_importe: 0,
      fin_previsto_eur: null,
      vacio: false,
    };
    const euros = (n: number) => `${n} €`;
    expect(contarInforme(vista, euros).map(({ cifra, texto }) => `${cifra} ${texto}`)).toEqual([
      "1 cierra en 14 días",
      "2 presentadas sin resultado",
      "9 ofertas abiertas",
      "1 ganada, por 210000 €",
    ]);

    expect(contarAnio(vista, euros)).toBeNull();
    expect(contarAnio({ ...vista, ganado_anio_eur: 100, fin_previsto_eur: 250 }, euros)).toBe(
      "En 2026 llevas 100 € y acabarías en 250 €.",
    );
    // Sin base para decir en qué acabaría, se calla; lo que no suma se dice.
    expect(contarAnio({ ...vista, objetivo_eur: 900, ganadas_sin_importe: 1 }, euros)).toBe(
      "En 2026 llevas 0 € de 900 €. 1 ganada sin importe.",
    );
  });

  it.each([
    ["enviado:3/3", "enviado a 3 personas."],
    ["enviado:2/3", "enviado a 2 de 3; los demás correos se rechazaron."],
    ["vacio", "no se envió porque no había nada que contar."],
    ["uno_nuevo", "uno_nuevo"],
  ])("el último envío, %s, se explica", (codigo, frase) => {
    expect(explicarEstado(codigo)).toBe(frase);
  });
});
