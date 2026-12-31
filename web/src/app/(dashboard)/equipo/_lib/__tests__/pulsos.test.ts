/** Equipo › Actividad: el trazo de cada oferta, qué se cuenta y a quién se propone. */
import { describe, expect, it } from "vitest";
import type { OrganizationMember } from "@/hooks/use-organization";
import type { OfertaPulso, Pulso } from "../personas";
import {
  aQuienPasarla,
  fraseActividad,
  type Momento,
  pasarlaA,
  queEnsenar,
  queHizo,
  rotulosDias,
  trazo,
  ultimoDe,
} from "../pulsos";

const momento = (dia: number, extra: Partial<Momento> = {}) =>
  ({ dia, cuando: "", evento: "pursuit.updated", cambios: [], fuerza: 1, movimientos: 1, ...extra }) as Momento;
const oferta = (pursuit_id: number, extra: Partial<OfertaPulso> = {}) =>
  ({
    pursuit_id,
    titulo: `Expediente ${pursuit_id}`,
    organo: `Órgano ${pursuit_id}`,
    status: "preparing",
    momentos: [],
    quieta: false,
    dias_sin_moverse: 1,
    ...extra,
  }) as OfertaPulso;
const pulso = (ofertas: OfertaPulso[], extra: Partial<Pulso> = {}) =>
  ({ organization_id: 7, desde: "2027-01-01", ofertas, movidas_semana: 0, personas: [], ...extra }) as Pulso;
const persona = (user_id: number, display_name: string) => ({ user_id, display_name }) as OrganizationMember;

describe("trazo", () => {
  it("un latido por día con movimiento, más alto cuanto más pesa, y la línea sigue desde el último", () => {
    const { latidos, resto } = trazo([momento(0, { fuerza: 1 }), momento(13, { fuerza: 3 })]);
    expect(latidos).toBe(
      "M0.0 38H13.0L18.0 29L23.0 43L26.0 38H533.0L538.0 11L543.0 43L546.0 38", // 38 − 9 y 38 − 27
    );
    expect(resto).toBe("M546.0 38H560");
  });

  it("antes de abrirse no hay línea, y sin movimientos solo queda la quieta", () => {
    expect(trazo([momento(5, { evento: "pursuit.created" })]).latidos).toMatch(/^M213\.0 38H213\.0L/);
    expect(trazo([])).toEqual({ latidos: "", resto: "M0.0 38H560" });
  });
});

it("los días se rotulan desde el primero de la ventana y el último es hoy", () => {
  expect(rotulosDias("2027-01-01").map(({ texto }) => texto)).toEqual(["vie 1", "mar 5", "dom 10", "hoy"]);
});

describe("queHizo", () => {
  const cambio = (campo: string, hasta: string) =>
    momento(1, { cambios: [{ campo, desde: null, hasta }] as Momento["cambios"] });

  it.each([
    ["la decisión manda sobre la fase", cambio("decision", "go"), "Decidió ir a por ella"],
    ["la que se deja también", cambio("decision", "no_go"), "Decidió no ir a por ella"],
    ["la fase, por su nombre", cambio("status", "submitted"), "La pasó a «Presentada»"],
    [
      "la tarea terminada",
      momento(1, { evento: "tarea_hecha", detalle: "Leer el pliego" }),
      "Terminó «Leer el pliego»",
    ],
    ["el comentario", momento(1, { evento: "comentario" }), "Escribió en la conversación"],
    [
      "lo que no tiene frase propia usa el verbo del listado",
      momento(1, { evento: "checklist_evaluated" }),
      "Evaluó el go/no-go",
    ],
    ["un tipo desconocido no se inventa", momento(1, { evento: "pursuit.archived" }), "Pursuit.archived"],
    [
      "más de un movimiento ese día",
      momento(1, { evento: "comentario", movimientos: 3 }),
      "Escribió en la conversación y 2 cosas más",
    ],
  ])("%s", (_, m, frase) => {
    expect(queHizo(m)).toBe(frase);
  });
});

describe("qué se enseña", () => {
  const quieta = oferta(1, { quieta: true, dias_sin_moverse: 12, responsable_user_id: 5 });
  const deAna = oferta(2, { responsable_user_id: 6 });
  const tocadaPorAna = oferta(3, { responsable_user_id: 5, momentos: [momento(3, { actor_user_id: 6 })] });
  // La API las manda con las quietas al final.
  const todo = pulso([deAna, tocadaPorAna, quieta], { movidas_semana: 2 });

  it("las quietas suben arriba, y una persona ve lo que lleva y lo que ha tocado", () => {
    expect(queEnsenar(todo, null).map(({ pursuit_id }) => pursuit_id)).toEqual([1, 2, 3]);
    expect(queEnsenar(todo, 6).map(({ pursuit_id }) => pursuit_id)).toEqual([2, 3]);
    expect(ultimoDe(quieta)).toBe("12 días quieta");
    expect(ultimoDe(deAna)).toBe("ayer");
  });

  it("la frase cuenta lo que se mueve y nombra lo que espera", () => {
    expect(fraseActividad(todo, queEnsenar(todo, null), null)).toEqual({
      primera: "2 ofertas se han movido esta semana.",
      segunda: "Órgano 1 lleva 12 días quieta.",
      espera: true,
    });
    expect(fraseActividad(todo, queEnsenar(todo, 6), "Ana")).toEqual({
      primera: "En qué anda Ana.",
      segunda: "Ninguna se ha quedado quieta.",
      espera: false,
    });
    expect(fraseActividad(todo, [], "Leo").primera).toBe("Leo no está en ninguna oferta.");
    expect(fraseActividad(pulso([]), [], null)).toEqual({
      primera: "Todavía no hay ofertas abiertas.",
      segunda: null,
      espera: false,
    });
    const dos = pulso([quieta, oferta(4, { quieta: true, dias_sin_moverse: 8 })], { movidas_semana: 1 });
    expect(fraseActividad(dos, queEnsenar(dos, null), null)).toMatchObject({
      primera: "1 oferta se ha movido esta semana.",
      segunda: "2 llevan una semana o más quietas.",
    });
  });
});

it("se propone a quien menos lleva, y a uno mismo por su nombre", () => {
  const [ana, leo] = [persona(6, "Ana Vega"), persona(8, "Leo Mas")];
  const datos = pulso([], { personas: [{ user_id: 6, ofertas: 4 }] });
  expect(aQuienPasarla(datos, [ana, leo])).toBe(leo);
  expect(aQuienPasarla(datos, [])).toBeUndefined();
  expect(pasarlaA(datos, leo, 6)).toBe("Pasarla a Leo, que no lleva ninguna");
  expect(pasarlaA(datos, ana, 1)).toBe("Pasarla a Ana, que lleva 4");
  expect(pasarlaA(datos, leo, 8)).toBe("Llevarla yo");
});
