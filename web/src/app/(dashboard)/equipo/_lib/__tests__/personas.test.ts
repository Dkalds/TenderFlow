/** Las reglas de Equipo › Personas: qué puede cambiar cada rol, quién seguiría con cada oferta y dónde cae alguien en la isla. */
import { describe, expect, it } from "vitest";
import type { OrganizationMember, OrganizationRole } from "@/hooks/use-organization";
import type { OrganizationInvitation } from "../../_hooks/use-invitations";
import { correosDe } from "../correos";
import { alturaEn, ISLA_ANCHA, ISLA_ESTRECHA, mancha, repartir } from "../isla";
import {
  antesDeBajar,
  esperaDe,
  fraseDeEspera,
  hastaCuando,
  type OfertaPulso,
  proponerRelevo,
  type Pulso,
  quienesSiguen,
  quienPuedeSeguir,
  relevosDe,
  rolesPosibles,
} from "../personas";

const persona = (user_id: number, role: OrganizationRole, display_name = `P${user_id}`): OrganizationMember => ({
  organization_id: 7,
  user_id,
  role,
  status: "active",
  display_name,
  email: `p${user_id}@ejemplo.es`,
  created_at: "2026-01-01T10:00:00Z",
  updated_at: "2026-06-15T10:00:00Z",
});

const oferta = (pursuit_id: number, responsable_user_id: number | null, tareas: OfertaPulso["tareas"] = []) =>
  ({ pursuit_id, responsable_user_id, tareas, titulo: `Oferta ${pursuit_id}` }) as OfertaPulso;

describe("rolesPosibles", () => {
  it.each<[string, OrganizationRole, OrganizationMember, string[]]>([
    ["la propiedad no la cambia nadie", "owner", persona(1, "owner"), []],
    ["quien tiene la propiedad reparte los tres", "owner", persona(2, "admin"), ["viewer", "member", "admin"]],
    ["un administrador no nombra a otro", "admin", persona(3, "member"), ["viewer", "member"]],
    ["ni toca a otro administrador", "admin", persona(4, "admin"), []],
    ["pero sí se baja a sí mismo", "admin", persona(9, "admin"), ["viewer", "member"]],
    ["un miembro no cambia nada", "member", persona(3, "viewer"), []],
  ])("%s", (_caso, miRol, quien, esperado) => {
    expect(rolesPosibles(miRol, quien, 9)).toEqual(esperado);
  });
});

describe("el relevo de quien se va", () => {
  const equipo = [
    persona(1, "owner", "Irene Soto"),
    persona(2, "member", "Marta"),
    persona(3, "viewer"),
    persona(9, "member"),
  ];
  const pulso = {
    ofertas: [
      oferta(10, 9, [{ user_id: 9, tarea_ids: [71, 72] }]),
      oferta(11, 9),
      oferta(12, 9),
      oferta(20, 2, [{ user_id: 9, tarea_ids: [80] }]),
      oferta(30, 1),
    ],
    personas: [
      { user_id: 9, ofertas: 3 },
      { user_id: 2, ofertas: 1 },
      { user_id: 1, ofertas: 1 },
    ],
  } as Pulso;

  it("propone a quien menos lleva, contando lo que ya le ha dado, y nunca a quien solo lee", () => {
    const candidatos = quienPuedeSeguir(equipo, 9);
    expect(candidatos.map(({ user_id }) => user_id)).toEqual([1, 2]);
    // 1 y 2 empatan a una: se reparten por turnos. La 20 ya la lleva 2, y se queda con la tarea.
    expect(proponerRelevo(pulso, 9, candidatos)).toEqual({ 10: 1, 11: 2, 12: 1, 20: 2 });
  });

  it("viaja con las tareas exactas, que es lo que permite deshacerlo", () => {
    const relevos = relevosDe(pulso, 9, { 10: 1, 11: 2, 20: 2 });
    expect(relevos).toEqual([
      { pursuit_id: 10, con_user_id: 1, responsable: true, tarea_ids: [71, 72] },
      { pursuit_id: 11, con_user_id: 2, responsable: true, tarea_ids: [] },
      { pursuit_id: 20, con_user_id: 2, responsable: false, tarea_ids: [80] },
    ]);
    expect(quienesSiguen(relevos, equipo)).toBe("Irene y Marta");
  });

  it("sin nadie que pueda seguir no propone a nadie", () => {
    expect(proponerRelevo(pulso, 9, [])).toEqual({});
    expect(relevosDe(pulso, 9, {})).toEqual([]);
  });
});

describe("las invitaciones", () => {
  const ahora = Date.parse("2026-12-10T09:00:00Z");
  const invitacion = (email: string, expires_at: string, status: OrganizationInvitation["status"] = "invited") =>
    ({ id: 1, email, expires_at, status, role: "member" }) as OrganizationInvitation;

  it.each([
    ["2026-12-10T12:00:00Z", { texto: "caduca hoy", urgente: true }],
    ["2026-12-11T12:00:00Z", { texto: "caduca mañana", urgente: true }],
    ["2026-12-16T12:00:00Z", { texto: "quedan 6 días", urgente: false }],
  ])("con plazo hasta %s", (hasta, esperado) => {
    expect(esperaDe(invitacion("a@ejemplo.es", hasta), ahora)).toEqual(esperado);
  });

  it("el titular nombra a quien falta y calla si no hay ninguna", () => {
    expect(fraseDeEspera([invitacion("nuria@ejemplo.es", "", "expired")])).toEqual({
      texto: "Nuria aún no ha entrado.",
      urgente: true,
    });
    expect(fraseDeEspera([])).toBeNull();
    // La lista no sabe si el correo llegó: no puede decir que va en camino.
    expect(fraseDeEspera([invitacion("nuria@ejemplo.es", "2099-01-01T00:00:00Z")])?.texto).toBe(
      "1 invitación sin aceptar.",
    );
  });

  it("de un texto pegado saca los correos sin repetir y aparta los mal escritos", () => {
    expect(correosDe("Ana <Ana@ejemplo.es>, luis@ejemplo.es; ana@ejemplo.es\nmal@")).toEqual({
      correos: ["ana@ejemplo.es", "luis@ejemplo.es"],
      malEscritos: ["mal@"],
      dentro: [],
    });
  });

  it("a quien ya está en el equipo no lo cuenta como invitación: reinvitarlo le cambiaría el rol", () => {
    const equipo = [{ email: "Ana@ejemplo.es" }, { email: null }];
    expect(correosDe("ana@ejemplo.es, luis@ejemplo.es", equipo)).toEqual({
      correos: ["luis@ejemplo.es"],
      malEscritos: [],
      dentro: ["ana@ejemplo.es"],
    });
  });
});

describe("antes de bajar a alguien", () => {
  it("dice lo que no vuelve al deshacer, y no pregunta si no se pierde nada", () => {
    expect(antesDeBajar(persona(3, "viewer"), "admin", false)).toBeNull();
    expect(antesDeBajar(persona(3, "member", "Pablo"), "viewer", false)).toBe(
      "¿Bajas a Pablo a solo lectura? Sus reglas dejan de compartirse con el equipo. Eso no vuelve al deshacer.",
    );
    expect(antesDeBajar(persona(2, "admin", "Marta"), "member", false)).toBe(
      "¿Bajas a Marta a miembro? Sus webhooks se apagan y las invitaciones que mandó dejan de valer. Eso no vuelve al deshacer.",
    );
  });

  it("quien se baja a sí mismo sabe que no puede volver a subirse", () => {
    expect(antesDeBajar(persona(2, "admin"), "member", true)).toMatch(
      /^¿Dejas de administrar el equipo\?.+tendrá que subirte quien tiene la propiedad\.$/,
    );
  });
});

it("quien se fue otro año lleva el año", () => {
  const seFue = persona(5, "member");
  expect(hastaCuando(seFue, new Date("2026-12-01"))).toBe("hasta junio");
  expect(hastaCuando(seFue, new Date("2027-02-01"))).toBe("hasta junio de 2026");
});

describe("la isla", () => {
  it.each([
    ["ancha", ISLA_ANCHA],
    ["estrecha", ISLA_ESTRECHA],
  ])("en la %s cada sitio está en la altura de su rol, y los del mar, en el agua", (_talla, isla) => {
    isla.sitios.forEach((sitios, altura) => {
      for (const sitio of sitios) expect(alturaEn(isla, sitio)).toBe(altura);
    });
    for (const sitio of isla.mar) expect(alturaEn(isla, sitio)).toBeNull();
    expect(mancha(isla.alturas[0], 0.05)).toMatch(/^M[\d.]+ [\d.]+(C[\d.\s-]+){14}Z$/);
  });

  it("si no caben, el último sitio es para contar a los demás", () => {
    expect(repartir([1, 2, 3], 3)).toEqual({ caben: [1, 2, 3], fuera: 0 });
    expect(repartir([1, 2, 3, 4, 5], 3)).toEqual({ caben: [1, 2], fuera: 3 });
  });
});
