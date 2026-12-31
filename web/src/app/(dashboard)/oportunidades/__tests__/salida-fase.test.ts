import { describe, expect, it } from "vitest";
import type { Pursuit } from "@/hooks/use-pursuits";
import type { Schemas } from "@/lib/api-types";
import { bloqueosAparte } from "../_lib/bloqueos-entrega";
import { salidaDeFase } from "../_lib/salida-fase";
import { oportunidad } from "./oportunidad";

const salidaDe = (cambios: Partial<Pursuit>, contexto?: Parameters<typeof salidaDeFase>[1]) =>
  salidaDeFase(oportunidad(cambios), contexto);

const paso = (salida: ReturnType<typeof salidaDeFase>, clave: string) =>
  salida.pasos.find((candidato) => candidato.clave === clave);

describe("salidaDeFase", () => {
  it("nombra la fase de la que hay que salir y cuenta solo lo que hay hecho", () => {
    const salida = salidaDe({ status: "identified", responsible_user_id: 4 });
    expect(salida.titulo).toBe("Para salir de «Identificada»");
    expect(salida.pasos.map((p) => p.clave)).toEqual(["responsable", "plazo", "proxima"]);
    expect(salida.hechos).toBe(1);
    expect(salida.accion).toEqual({
      tipo: "avanzar",
      destino: "qualifying",
      etiqueta: "Empezar a cualificar",
      bloqueo: null,
    });
  });

  it("bloquea empezar la oferta mientras no haya GO, y dice por qué", () => {
    const salida = salidaDe({ status: "go_no_go" });
    expect(paso(salida, "decision")).toMatchObject({ hecho: false, requerido: true });
    expect(salida.accion).toMatchObject({
      tipo: "avanzar",
      destino: "preparing",
      bloqueo: "Preparar o presentar una oferta exige la decisión GO.",
    });
  });

  it("con el GO y su motivo, deja avanzar", () => {
    const salida = salidaDe({
      status: "go_no_go",
      decision: "go",
      decision_reason: "Encaja",
      offer_price_eur: 2_080_000,
    });
    expect(salida.hechos).toBe(3);
    expect(salida.accion).toMatchObject({ tipo: "avanzar", bloqueo: null });
  });

  it("con el NO-GO la salida es retirarla; desde Presentada, registrar el resultado", () => {
    const conNoGo = salidaDe({ status: "go_no_go", decision: "no_go", decision_reason: "Sin solvencia" });
    expect(conNoGo.accion).toEqual({ tipo: "cerrar", etiqueta: "Retirar la oportunidad" });
    expect(conNoGo.hechos).toBe(2);
    expect(salidaDe({ status: "submitted", decision: "go" }).accion).toEqual({
      tipo: "cerrar",
      etiqueta: "Registrar resultado",
    });
  });

  it("no da por pendiente lo que todavía no sabe", () => {
    // Sin kit cargado, el paso no es «no»: es «no se sabe», y no cuenta.
    const sinKit = salidaDe({ status: "preparing", decision: "go" });
    expect(paso(sinKit, "kit")?.hecho).toBeNull();
    expect(sinKit.hechos).toBe(0);

    const conKit = (listos: number) =>
      paso(
        salidaDe({ status: "preparing", decision: "go" }, { kit: { listos, total: 3, estado_ficha: "extraida" } }),
        "kit",
      );
    expect(conKit(2)).toMatchObject({ hecho: false, detalle: "2 de 3 listos" });
    expect(conKit(3)?.hecho).toBe(true);
  });

  it("un pliego sin requisitos extraídos no se cuenta como contraste pendiente", () => {
    const contraste = (requisitos_extraidos: number, desconocido_extraidos: number, ficha_estado = "extracted") =>
      paso(
        salidaDe(
          { status: "qualifying" },
          { contraste: { requisitos_extraidos, desconocido_extraidos, ficha_estado } },
        ),
        "contraste",
      );
    expect(contraste(0, 0)).toMatchObject({ hecho: null, detalle: "La ficha del pliego no recoge requisitos" });
    expect(contraste(12, 3)).toMatchObject({ hecho: false, detalle: "3 de 12 sin contrastar" });
  });

  it.each([
    ["sin_ficha", null, "Aún no se ha leído el pliego"],
    ["sin_ficha", "pending", "Aún no se ha leído el pliego"],
    ["fallida", "failed", "La lectura del pliego falló"],
  ] as const)("un pliego sin leer no se da por vacío (%s, %s)", (estado_ficha, ficha_estado, detalle) => {
    const kit = { listos: 0, total: 0, estado_ficha };
    const contraste = { requisitos_extraidos: 0, desconocido_extraidos: 0, ficha_estado };
    expect(paso(salidaDe({ status: "preparing" }, { kit }), "kit")).toMatchObject({ hecho: null, detalle });
    expect(paso(salidaDe({ status: "qualifying" }, { contraste }), "contraste")).toMatchObject({ detalle });
  });

  it("un pliego ya leído del que no salen documentos se dice así", () => {
    const kit = { listos: 0, total: 0, estado_ficha: "extraida" as const };
    expect(paso(salidaDe({ status: "preparing" }, { kit }), "kit")).toMatchObject({
      hecho: null,
      detalle: "La ficha del pliego no recoge documentos exigidos",
    });
  });

  it.each<[string, Partial<Pursuit>, Record<string, string | undefined>]>([
    // El plazo lo publica el órgano: no hay nada que abrir en la ficha.
    ["identificada", { status: "identified" }, { responsable: "responsable", proxima: "proxima", plazo: undefined }],
    ["en decisión", { status: "go_no_go" }, { oferta: "oferta", decision: "decision", motivo: "decision" }],
    ["presentada", { status: "submitted", decision: "go" }, { adjudicacion: undefined }],
    ["ganada", { status: "won", decision: "go", outcome: "won" }, { motivo: "campos", importe: "campos" }],
    // Arrastrado desde una fase anterior, conserva su lugar.
    ["preparando", { status: "preparing", decision: "go" }, { responsable: "responsable" }],
  ])("%s: cada hueco dice dónde se completa, y lo que depende de fuera no", (_caso, cambios, lugares) => {
    const salida = salidaDe(cambios);
    expect(Object.fromEntries(Object.keys(lugares).map((clave) => [clave, paso(salida, clave)?.lugar]))).toEqual(
      lugares,
    );
  });

  it("la oferta se llama igual en todas las fases", () => {
    const textos = (["qualifying", "go_no_go", "preparing"] as const).map(
      (status) => paso(salidaDe({ status, decision: "go" }), "oferta")?.texto,
    );
    expect(textos).toEqual([
      "Oferta prevista estimada",
      "Oferta prevista fijada",
      "Oferta prevista con el precio final",
    ]);
  });

  it("arrastra los huecos de las fases anteriores, diciendo de dónde vienen", () => {
    const salida = salidaDe(
      { status: "preparing", decision: "go", decision_reason: "Encaja", offer_price_eur: 2_000_000 },
      { kit: { listos: 3, total: 3, estado_ficha: "extraida" } },
    );
    // Lo suyo primero; detrás, lo que quedó sin hacer por el camino.
    expect(salida.pasos.slice(0, 2).map((p) => p.clave)).toEqual(["kit", "oferta"]);
    expect(paso(salida, "responsable")).toMatchObject({
      hecho: false,
      detalle: "Quedó pendiente en «Identificada»",
    });
    // El precio ya está en la lista de la fase: no se repite con otro nombre.
    expect(salida.pasos.filter((p) => p.clave === "oferta")).toHaveLength(1);
    // Un paso sin dato no es deuda: el contraste del pliego no se arrastra.
    expect(paso(salida, "contraste")).toBeUndefined();
  });

  it("de una cerrada enseña lo que quedó registrado, sin acción que ofrecer", () => {
    const ganada = salidaDe({ status: "won", decision: "go", outcome: "won", awarded_amount_eur: 2_000_000 });
    expect(ganada.titulo).toBe("Lo que quedó registrado al cerrar");
    expect(ganada.accion).toBeNull();
    expect(paso(ganada, "resultado")?.texto).toBe("Resultado registrado: Ganada");
    expect(paso(ganada, "importe")?.hecho).toBe(true);
    expect(paso(ganada, "motivo")?.hecho).toBe(false);

    // El importe solo se exige en las ganadas: en una pérdida es de otro, y
    // retirarla no adjudica nada.
    expect(paso(salidaDe({ status: "lost", decision: "go", outcome: "lost" }), "importe")).toBeUndefined();
    expect(paso(salidaDe({ status: "withdrawn", outcome: "cancelled" }), "importe")).toBeUndefined();
  });
});

describe("bloqueosAparte", () => {
  const item = (nombre: string, listo: boolean) => ({ nombre, listo }) as Schemas["ItemKit"];
  const control = {
    requisitos: [item("DEUC", false), item("Memoria", true)],
    bloqueos: [
      "Asigna un responsable de la oferta.",
      "Falta el precio de la oferta.",
      "El precio no cubre los costes de ejecución.",
      "SOBRE A · DEUC: pendiente (sin asignar).",
    ],
  };

  it("deja fuera lo que la lista ya dice: responsable, precio y documentos del kit", () => {
    expect(bloqueosAparte(control, { offer_price_eur: null })).toEqual(["El precio no cubre los costes de ejecución."]);
  });

  it("con el precio a cero el paso consta hecho, así que el bloqueo se cuenta", () => {
    expect(bloqueosAparte(control, { offer_price_eur: 0 })).toContain("Falta el precio de la oferta.");
  });
});
