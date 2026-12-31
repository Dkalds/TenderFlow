import { describe, expect, it } from "vitest";
import type { PursuitTask } from "@/hooks/use-pursuit-tasks";
import type { Pursuit } from "@/hooks/use-pursuits";
import { oportunidad } from "../../../__tests__/oportunidad";
import { salidaDeFase } from "../../../_lib/salida-fase";
import { fasesDe } from "../fases-ficha";
import { fraseDeFase, type ContextoFrase } from "../frase-fase";
import { loSiguiente } from "../lo-siguiente";
import { HILO, LIENZO, cauce, eje, perfilDe, tramoVertical } from "../rio-ficha";
import { lugarDe } from "../vistas";

const AHORA = Date.parse("2026-12-31T09:00:00Z");

describe("lugarDe", () => {
  it.each([
    [null, "resumen", false],
    ["encaje", "encaje", false],
    ["precio", "precio", false],
    ["pliego", "encaje", false],
    ["adjuntos", "oferta", false],
    ["conversacion", "resumen", true],
    ["no-existe", "resumen", false],
    ["toString", "resumen", false],
  ])("?tab=%s abre %s", (tab, vista, conversacion) => {
    expect(lugarDe(tab)).toEqual({ vista, conversacion });
  });
});

describe("fraseDeFase", () => {
  const contraste = { ficha_estado: "extracted", requisitos_extraidos: 9, no_cumple: 1, desconocido_extraidos: 1 };
  const decir = (cambios: Partial<Pursuit>, contexto: ContextoFrase = {}) => {
    const { primera, segunda, espera } = fraseDeFase(oportunidad(cambios), contexto, AHORA);
    return [`${primera} ${segunda ?? ""}`.trim().replaceAll("\u2060", ""), espera];
  };

  it.each<[Partial<Pursuit>, ContextoFrase, string, boolean]>([
    [{ status: "identified" }, {}, "Acaba de entrar. Toca ver si encaja.", false],
    [
      { status: "identified" },
      { contraste: { ...contraste, ficha_estado: null } },
      "Acaba de entrar. Toca leer el pliego.",
      false,
    ],
    // Solo cuenta la duda, como «Lo siguiente»: el que no se cumple ya está visto.
    [{ status: "qualifying" }, { contraste }, "Midiendo si encaja. Falta 1 requisito por cerrar.", false],
    [
      { status: "qualifying" },
      { contraste: { ...contraste, no_cumple: 2, desconocido_extraidos: 0 } },
      "Midiendo si encaja. No cumples 2 requisitos. Toca decidir.",
      false,
    ],
    [
      { status: "qualifying" },
      { contraste: { ...contraste, no_cumple: 0, desconocido_extraidos: 0 } },
      "Midiendo si encaja. Ya se puede decidir.",
      false,
    ],
    [{ status: "go_no_go" }, {}, "Espera tu Go/No-Go.", true],
    [{ status: "go_no_go", decision: "no_go" }, {}, "Se decidió que no. Falta retirarla.", true],
    [{ status: "preparing", decision: "go" }, { kit: { listos: 7, total: 8 } }, "A por ella. Falta 1 documento.", true],
    [{ status: "preparing", decision: "go" }, { kit: { listos: 8, total: 8 } }, "A por ella. Falta presentarla.", true],
    [{ status: "preparing", decision: "go" }, {}, "A por ella. Toca preparar la oferta.", true],
    [{ status: "submitted" }, {}, "Presentada. Ahora decide el órgano.", false],
    [{ status: "won" }, {}, "Ganada. Ahora es un contrato.", false],
    [{ status: "lost", outcome_reason_code: "precio" }, {}, "Perdida. Precio.", false],
    [{ status: "lost" }, {}, "Perdida. Falta anotar por qué.", true],
    [{ status: "withdrawn", outcome_reason_code: "no_encaja" }, {}, "Retirada. No encaja.", false],
  ])("%o", (cambios, contexto, texto, espera) => {
    expect(decir(cambios, contexto)).toEqual([texto, espera]);
  });

  it("con el plazo vencido lo dice, salvo si ya está presentada", () => {
    const vencido = "2026-12-20T12:00:00Z";
    expect(decir({ status: "preparing", decision: "go", tender_deadline: vencido })).toEqual([
      "A por ella. El plazo ya pasó.",
      true,
    ]);
    expect(decir({ status: "submitted", tender_deadline: vencido })[0]).toBe("Presentada. Ahora decide el órgano.");
  });
});

describe("loSiguiente", () => {
  const tarea = (id: number, titulo: string, vence: string | null, mas: Partial<PursuitTask> = {}) =>
    ({ id, titulo, vence, estado: "pendiente", dependencias: [], ...mas }) as PursuitTask;
  const lista = (cambios: Partial<Pursuit>, tareas: PursuitTask[] = []) => {
    const pursuit = oportunidad(cambios);
    return loSiguiente({ pursuit, tareas, pasos: salidaDeFase(pursuit).pasos, ahora: AHORA });
  };

  it("lo vencido y lo de hoy, luego lo que cierra la fase y luego lo que tiene fecha", () => {
    const pasos = lista({ status: "go_no_go", offer_price_eur: 1, responsible_user_id: 4, next_action: "Reunión" }, [
      tarea(1, "Pedir el aval", "2027-01-05"),
      tarea(2, "Hablar con el socio", "2026-12-31"),
      tarea(3, "Leer el anexo", "2026-12-29"),
      tarea(4, "Sin fecha", null),
      tarea(5, "Hecha", "2026-12-30", { estado: "hecha" }),
    ]);
    expect(pasos.map(({ texto }) => texto.replaceAll("\u2060", ""))).toEqual([
      "Leer el anexo",
      "Hablar con el socio",
      "Decidir Go/No-Go",
      "Pedir el aval",
      "Sin fecha",
    ]);
  });

  it("una tarea dice a cuáles espera, y una ya hecha no frena", () => {
    const pasos = lista({ status: "submitted", next_action: "x" }, [
      tarea(1, "Firmar", null, { dependencias: [2, 3] }),
      tarea(2, "Revisar", null),
      tarea(3, "Escribir", null, { estado: "hecha" }),
    ]);
    expect(pasos.find(({ clave }) => clave === "tarea-1")?.previas).toEqual(["Revisar"]);
  });

  it("sin tareas, lo que se escribió a mano", () => {
    const pasos = lista({
      status: "submitted",
      decision: "go",
      decision_reason: "Encaja",
      responsible_user_id: 4,
      offer_price_eur: 1,
      next_action: "Seguir la mesa",
      next_action_due: "2027-01-02",
    });
    expect(pasos).toMatchObject([{ clave: "a-mano", texto: "Seguir la mesa", dias: 2 }]);
  });

  it("no pide lo que depende del órgano", () => {
    expect(lista({ status: "submitted", next_action: "x" }).map(({ clave }) => clave)).not.toContain("adjudicacion");
  });
});

describe("fasesDe", () => {
  const paso = (to: string, created_at: string) => ({ created_at, payload: { changes: { status: { to } } } }) as never;
  const fases = (cambios: Partial<Pursuit>) =>
    fasesDe(oportunidad(cambios)).map(({ titulo, detalle, hecha, actual }) =>
      [hecha ? "✓" : actual ? "·" : " ", titulo, detalle?.replaceAll("\u00a0", " ")].join("|"),
    );

  it("una retirada solo da por hechas las fases que pisó", () => {
    expect(
      fases({
        status: "withdrawn",
        decision: "no_go",
        decision_at: "2026-10-05T10:00:00Z",
        closed_at: "2026-10-05T10:00:00Z",
        events: [paso("qualifying", "2026-10-01T10:00:00Z")],
      }),
    ).toEqual([
      "✓|Identificada|23 sept",
      "✓|En cualificación|1 oct",
      "✓|Decisión|No-Go, 5 oct",
      " |Preparando oferta|",
      " |Presentada|",
      "·|Retirada|5 oct",
    ]);
  });

  it("el plazo es el de presentar: «hasta» o «acabó», y presentada, el día en que se hizo", () => {
    const presentar = (cambios: Partial<Pursuit>) => fases({ status: "preparing", decision: "go", ...cambios })[4];
    expect(presentar({ tender_deadline: "2999-01-08T12:00:00Z" })).toBe(" |Presentada|Hasta el 8 ene");
    expect(presentar({ tender_deadline: "2020-01-08T12:00:00Z" })).toBe(" |Presentada|Acabó el 8 ene");
    expect(presentar({ status: "submitted", submitted_at: "2020-01-07T12:00:00Z" })).toBe("·|Presentada|7 ene");
  });

  it("la adjudicación prevista solo es una fecha si está publicada; estimada, un intervalo", () => {
    const prevista = { fecha: "2027-02-01", p25: "2027-01-20", p75: "2027-02-14", n: 12 };
    const resultado = (metodo: "hito" | "estimacion") =>
      fases({ status: "submitted", expected_award: { ...prevista, metodo } as Pursuit["expected_award"] })[5];
    expect(resultado("hito")).toBe(" |Resultado|1 feb");
    expect(resultado("estimacion")).toBe(" |Resultado|Entre 20 ene y 14 feb");
  });
});

describe("el río", () => {
  it("cada vista da un perfil del mismo largo y nunca baja del hilo", () => {
    const ancho = perfilDe(() => 36);
    const seco = perfilDe(() => -5);
    expect(ancho).toHaveLength(seco.length);
    expect(Math.min(...seco)).toBe(HILO);
  });

  it("el cauce llega de borde a borde y rodea su eje", () => {
    const puntos = [...cauce(perfilDe(() => 36)).matchAll(/(-?[\d.]+) (-?[\d.]+)/g)].map(([, x, y]) => [+x, +y]);
    expect(Math.min(...puntos.map(([x]) => x))).toBeLessThan(0);
    expect(Math.max(...puntos.map(([x]) => x))).toBeGreaterThan(LIENZO.ancho);
    for (const [x, y] of puntos) expect(Math.abs(y - eje(x))).toBeLessThan(36 * 1.13);
  });

  it("en móvil, una fila acaba donde empieza la siguiente", () => {
    const bordes = (i: number) => tramoVertical([34, 8, 34], i, 60).slice(1, -1).split("L");
    const abajo = bordes(0)[12].split(" ")[0];
    expect(bordes(1)[0].split(" ")[0]).toBe(abajo);
  });
});
