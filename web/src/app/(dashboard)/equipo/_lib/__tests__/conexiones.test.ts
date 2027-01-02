import { describe, expect, it } from "vitest";
import type { WebhookDelivery, WebhookOut } from "@/hooks/use-webhooks";
import type { ClaveDeOrganizacion } from "@/hooks/use-ajustes";
import {
  avisosOfrecidos,
  deQueAvisa,
  desplegar,
  dondeLlega,
  estadoDe,
  fraseConexiones,
  llegadaDe,
  porQueFalla,
  porReenviar,
  repartirLlaves,
  seguidasSinLlegar,
  tituloLlaves,
} from "../conexiones";

const conexion = (name: string, active: boolean, last_status: number | null, resto: Partial<WebhookOut> = {}) =>
  ({ id: 1, name, active, last_status, formato: "json", url: "https://crm.example/x", ...resto }) as WebhookOut;

const BIEN = conexion("Slack", true, 200);
const ROTA = conexion("CRM", true, 500);
const PARADA = conexion("ERP", false, 0);
const PAUSA = conexion("Teams", false, 200);
const SIN_PROBAR = conexion("BI", true, null);

describe("cómo está una conexión", () => {
  it.each([
    [BIEN, "bien"],
    [ROTA, "rota"],
    [conexion("CRM", true, 302), "rota"],
    [PARADA, "parada"],
    [PAUSA, "pausa"],
    [conexion("Nueva", false, null), "pausa"],
    [SIN_PROBAR, "sinProbar"],
  ])("%# → %s", (cual, estado) => expect(estadoDe(cual)).toBe(estado));

  it.each([
    [[], "Outvey todavía no avisa a ningún programa.", "Conecta Slack, Teams o el CRM.", false],
    [[BIEN], "Outvey avisa a un programa.", "Lo último le ha llegado.", false],
    [[BIEN, BIEN], "Outvey avisa a 2 programas.", "Lo último les ha llegado.", false],
    [[BIEN, ROTA, PAUSA], "Outvey avisa a 2 programas.", "CRM no responde.", true],
    [[BIEN, ROTA, PARADA], "Outvey avisa a 2 programas.", "2 no responden.", true],
    [[PARADA], "Ningún programa recibe avisos ahora.", "ERP está parada: no respondía.", true],
    [[BIEN, SIN_PROBAR], "Outvey avisa a 2 programas.", "Falta probar BI.", false],
    [[BIEN, PAUSA], "Outvey avisa a un programa.", "Teams en pausa.", false],
  ])("la frase %#", (conexiones, primera, segunda, espera) =>
    expect(fraseConexiones(conexiones)).toEqual({ primera, segunda, espera }),
  );

  it.each([
    [401, "json", "clave"],
    [403, "slack_blocks", "enlace"],
    [404, "json", "enlace"],
    [301, "json", "enlace"],
    [429, "json", null],
    [503, "json", null],
    [0, "json", null],
    [422, "json", null],
  ] as const)("un %i en %s se arregla con %s", (last_status, formato, arreglo) =>
    expect(porQueFalla({ last_status, formato }).arreglo).toBe(arreglo),
  );

  it("un canal se dice por su programa y lo demás por su dominio", () => {
    expect(dondeLlega({ formato: "slack_blocks", url: "https://hooks.slack.com/x" })).toBe("Canal de Slack");
    expect(dondeLlega({ formato: "json", url: "https://crm.example/api/avisos" })).toBe("crm.example");
  });
});

describe("de qué avisa", () => {
  it("«todo» y una familia entera se dicen con palabras", () => {
    expect(deQueAvisa(["*"])).toBe("De todo lo que pasa");
    expect(deQueAvisa(["plazo.*"])).toBe("Se acerca un cierre");
    expect(desplegar(["pursuit.*"])).toContain("pursuit.assigned");
  });

  it("una suscripción sin nombre aquí se conserva; una que la API no sirve no se ofrece", () => {
    expect(desplegar(["plazo.recordatorio", "watchlist_match"])).toEqual(["plazo.recordatorio", "watchlist_match"]);
    expect(avisosOfrecidos(["plazo.recordatorio", "solicitud_acceso.creada", "*"])).toEqual(["plazo.recordatorio"]);
  });

  it("la segunda convocatoria se deduce, y se dice como tal", () => {
    expect(deQueAvisa(["licitacion.relanzada"])).toMatch(/^Parece que /);
  });
});

describe("qué ha llegado", () => {
  const entrega = (id: number, estado: string | null, success = false) => ({ id, estado, success }) as WebhookDelivery;
  // De la más reciente a la más antigua, como las da la API.
  const entregas = [entrega(4, "pending"), entrega(3, "failed"), entrega(2, null), entrega(1, "delivered", true)];

  it("en cola no es perdida, y las seguidas se cuentan hasta la última que llegó", () => {
    expect(entregas.map(llegadaDe)).toEqual(["cola", "no", "no", "llego"]);
    expect(seguidasSinLlegar(entregas)).toBe(3);
    expect(seguidasSinLlegar(entregas.slice(0, 2))).toBe(2);
  });

  it("la que entró al reintentarse ha llegado, aunque su primer intento fallara", () => {
    expect(llegadaDe(entrega(5, "delivered", false))).toBe("llego");
  });

  it("solo se reenvían las que agotaron sus intentos: ni las que están en cola ni las pruebas", () => {
    expect(porReenviar(entregas)).toEqual([3]);
  });
});

describe("las llaves", () => {
  const HOY = Date.parse("2026-12-31T10:00:00Z");
  const clave = (id: number, expires_at: string | null, resto: Partial<ClaveDeOrganizacion> = {}) =>
    ({ id, expires_at, is_active: true, creator_left: false, ...resto }) as ClaveDeOrganizacion;

  it("primero las que piden cambiarse, y aparte las que ya no abren", () => {
    const { abren, cerradas } = repartirLlaves(
      [
        clave(1, null),
        clave(2, "2027-12-31T10:00:00Z"),
        clave(3, "2027-06-30T10:00:00Z", { creator_left: true }),
        clave(4, "2027-01-10T10:00:00Z"),
        clave(5, "2026-12-30T10:00:00Z"),
        clave(6, null, { is_active: false }),
      ],
      HOY,
    );
    expect(abren.map((llave) => [llave.clave.id, llave.dias, llave.urge])).toEqual([
      [4, 10, true],
      [3, 181, true],
      [2, 365, false],
      [1, null, false],
    ]);
    expect(cerradas.map(({ id }) => id)).toEqual([5, 6]);
    expect(tituloLlaves(abren)).toBe("Una llave es de alguien que ya no lleva el equipo");
    expect(tituloLlaves(abren.filter((llave) => !llave.clave.creator_left))).toBe("A una llave le queda poco");
    expect(tituloLlaves([])).toBe("Nadie entra con llave todavía");
  });
});
