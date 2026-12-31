/**
 * Las conclusiones de Dirección dichas con palabras. Lo que protegen: que una
 * frase no diga más de lo que sostienen las cifras que manda el backend.
 */
import { describe, expect, it } from "vitest";

import type { RadarBandaCalidad } from "@/components/pursuits/radar-quality";
import type { Schemas } from "@/lib/api-types";
import {
  comoAcabo,
  fechaDeCierre,
  fraseCierres,
  fraseCoste,
  fraseDonde,
  frasePorQueNoSalen,
  frasePrevisto,
  fraseRadar,
  pasaFiltro,
  type Cierre,
} from "../detalle";
import type { Corte } from "../formato";
import { filasPrincipales, fraseCorte, frasePerdidas, fraseTasa, nombreFila, type FilaCorte } from "../hoja";
import { frasePrimerDia, levantarAnioPublico, rotuloObjetivo, type AnioPublico } from "../primer-dia";

type Cuadro = Schemas["CuadroDireccion"];
const cuadro = (extra: Partial<Cuadro>) => ({ cierres: 0, ganadas: 0, perdidas: 0, retiradas: 0, ...extra }) as Cuadro;
const fila = (clave: string, extra: Partial<FilaCorte> = {}) => ({ clave, n: 5, ganadas: 2, ...extra }) as FilaCorte;
const corte = (filas: FilaCorte[], extra: Partial<Corte> = {}) => ({ clave: "tecnologia", filas, ...extra }) as Corte;
const llano = (texto: string) => texto.replace(/\s/g, " ");

describe("Resultado", () => {
  it.each([
    [0, "Aún no has ganado ninguna"],
    [0.02, "Ganas 1 de cada 50"],
    [0.41, "Ganas 4 de cada 10"],
    [0.97, "Ganas 9 de cada 10"],
    [1, "Las has ganado todas"],
  ])("una tasa de %s es «%s»", (tasa, frase) => {
    expect(fraseTasa(tasa)).toBe(frase);
  });

  it("de un corte solo destaca lo que el margen de error deja claro", () => {
    const sap = fila("SAP", { posicion: "por_encima" });
    const web = fila("DESARROLLO", { posicion: "por_debajo" });
    expect(fraseCorte(corte([sap, web]))).toBe("Tu fuerte es SAP. Desarrollo se te resiste.");
    expect(fraseCorte(corte([fila("SAP", { posicion: "en_linea" })]))).toBeNull();
    // Lo que no tiene tecnología no es un fuerte de nadie.
    expect(fraseCorte(corte([fila("sin clasificar", { posicion: "por_encima" })]))).toBeNull();
    expect(nombreFila({ clave: "tramo_importe" }, fila("hasta_100k", { etiqueta: "Hasta 100 k€" }))).toBe(
      "Hasta 100 k€",
    );
  });

  it("enseña las de más cierres, y las que tienen base delante de las que no", () => {
    const filas = filasPrincipales(
      corte([fila("A", { n: 9, valor: 0.2 }), fila("B", { n: 6, valor: 0.8 })], {
        filas_sin_base: [fila("C", { n: 4 }), fila("D", { n: 1 })],
      }),
      3,
    );
    expect(filas.map(({ clave }) => clave)).toEqual(["B", "A", "C"]);
  });

  it.each([
    ["precio", 1, "Casi todas se te van por precio"],
    ["precio", 0.6, "Más de la mitad se te va por precio"],
    ["tecnica", 0.5, "La mitad se te va por la oferta técnica"],
    ["solvencia", 0.34, "3 de cada 10 se te van por solvencia"],
    ["precio", 0.2, null],
    ["sin_codificar", 0.9, null],
  ])("con %s en %s dice «%s»", (motivo, pct, frase) => {
    expect(frasePerdidas([{ motivo, pct, n: 1 }])).toBe(frase);
  });
});

describe("Detalle", () => {
  it("el previsto se contrasta con el histórico, y sin él no se inventa", () => {
    const con = (fin_historico_eur: number | null) =>
      llano(
        frasePrevisto(
          cuadro({
            cumbre: {
              hoy: "",
              presentadas_despues: 0,
              presentadas_sin_importe: 0,
              fin_previsto_eur: 380_000,
              fin_historico_eur,
            },
          }),
        ),
      );
    expect(con(320_000)).toBe("Con tu histórico, el año acaba en 320.000 €, no en 380.000 €.");
    expect(con(380_000)).toBe("Sí. Con tu histórico, el año también acaba en 380.000 €.");
    expect(con(null)).toBe("Aún faltan cierres para contrastarlo.");
    expect(frasePrevisto(cuadro({}))).toBe("Aún faltan cierres para contrastarlo.");
  });

  it("dónde ganas: sin diferencias concluyentes, lo dice", () => {
    expect(fraseDonde(corte([fila("SAP", { posicion: "por_encima" }), fila("GIS", { posicion: "por_debajo" })]))).toBe(
      "SAP tira de ti y GIS te frena.",
    );
    expect(fraseDonde(corte([fila("SAP", { posicion: "en_linea" })]))).toBe("Aún no hay diferencias claras.");
    expect(fraseDonde(corte([]))).toBe("Aún faltan cierres para compararlo.");
    expect(fraseDonde(undefined)).toBe("Aún faltan cierres para compararlo.");
  });

  it.each([
    [
      { retiradas: 6, retiradas_por_motivo: [{ motivo: "sin_capacidad", n: 4, pct: 0.66 }] },
      "Te retiraste de 6. En 4 faltaba equipo.",
    ],
    [{ perdidas: 5, perdidas_por_motivo: [{ motivo: "precio", n: 5, pct: 1 }] }, "Casi todas se te van por precio."],
    [{ perdidas: 1, retiradas: 2 }, "Has perdido una y te has retirado de 2."],
    [{ perdidas: 1 }, "Has perdido una."],
    [{ retiradas: 2 }, "Te has retirado de 2."],
    [{}, "No has perdido ninguna ni te has retirado."],
  ])("por qué no salen: %o", (extra, frase) => {
    expect(frasePorQueNoSalen(cuadro(extra))).toBe(frase);
  });

  it("el Radar acierta solo cuando lo dice el backend", () => {
    const banda = (suficiente: boolean) => ({ suficiente }) as RadarBandaCalidad;
    const con = (radar_ordena_bien: boolean | null, suficientes: boolean[]) =>
      fraseRadar(
        cuadro({ radar_ordena_bien, radar_quality: { bandas: suficientes.map(banda) } as Schemas["RadarQuality"] }),
      );
    expect(con(true, [true, true])).toMatch(/^Sí\./);
    expect(con(false, [true, true])).toMatch(/^No\./);
    expect(con(null, [true, true])).toMatch(/puede ser azar/);
    expect(con(null, [true, false])).toMatch(/faltan cierres/);
  });

  it.each([
    [null, "Aún no hay costes apuntados."],
    [0.02, "Casi todo se va en ofertas que ganas."],
    [0.1, "1 de cada 10 euros se va en ofertas que no salen."],
    [0.6, "6 de cada 10 euros se van en ofertas que no salen."],
    [0.98, "Casi todo se va en ofertas que no salen."],
  ])("con una parte sin ganar de %s, «%s»", (parte_sin_ganar, frase) => {
    const gasto = { parte_sin_ganar } as Schemas["GastoPreventa"];
    expect(fraseCoste(cuadro({ gasto_preventa: gasto }))).toBe(frase);
  });

  it("con pocos costes lo dice, en vez de decir que no hay ninguno", () => {
    const gasto = { parte_sin_ganar: null, total_eur: 900 } as Schemas["GastoPreventa"];
    expect(fraseCoste(cuadro({ gasto_preventa: gasto }))).toBe("Aún hay pocos costes apuntados para saberlo.");
  });

  it("los cierres se filtran por resultado, por motivo y por si tienen coste", () => {
    const cierre = (extra: Partial<Cierre>) => ({ ganada: false, preventa_eur: 10, ...extra }) as Cierre;
    const precio = cierre({ motivo: "precio" });
    const mudo = cierre({ motivo: null, preventa_eur: null });
    const ganada = cierre({ ganada: true });
    const pasan = (filtro: string) => [precio, mudo, ganada].map((c) => pasaFiltro(c, filtro));
    expect(pasan("todos")).toEqual([true, true, true]);
    expect(pasan("ganados")).toEqual([false, false, true]);
    expect(pasan("perdidos")).toEqual([true, true, false]);
    expect(pasan("sin_coste")).toEqual([false, true, false]);
    expect(pasan("precio")).toEqual([true, false, false]);
    expect(pasan("sin_codificar")).toEqual([false, true, false]);
    expect([precio, mudo, ganada].map(comoAcabo)).toEqual(["Perdida, precio", "Perdida, falta el motivo", "Ganada"]);
  });

  it("la cifra del filtro es la del backend, no la de la lista recortada", () => {
    const con = cuadro({
      cierres: 12,
      ganadas: 1,
      perdidas: 11,
      perdidas_sin_motivo: 2,
      perdidas_por_motivo: [
        { motivo: "precio", n: 9, pct: 0.8 },
        { motivo: "sin_codificar", n: 2, pct: 0.2 },
      ],
      gasto_preventa: { sin_coste: 3 } as Schemas["GastoPreventa"],
    });
    expect(["todos", "ganados", "sin_coste", "precio", "sin_codificar"].map((f) => fraseCierres(con, f))).toEqual([
      "12 cierres: 1 ganado y 11 perdidos.",
      "1 ganado.",
      "3 cierres sin coste apuntado.",
      "9 perdidos por precio.",
      "2 perdidos sin motivo apuntado.",
    ]);
    // Por debajo del mínimo no llega el reparto por motivo.
    expect(fraseCierres(cuadro({ perdidas: 3, perdidas_sin_motivo: 2 }), "sin_codificar")).toBe(
      "2 perdidos sin motivo apuntado.",
    );
    expect(fraseCierres(cuadro({}), "todos")).toBe("Todavía no se ha cerrado ninguna.");
  });

  it("la fecha lleva el año solo si no es este", () => {
    expect(fechaDeCierre("2026-10-08T10:00:00Z", 2026)).toBe("8 oct");
    expect(fechaDeCierre("2025-10-08", 2026)).toBe("8 oct 2025");
    expect(fechaDeCierre(null, 2026)).toBe("Sin fecha");
  });
});

describe("el primer día", () => {
  const ANIO: AnioPublico = {
    anio: 2025,
    contratos: 4,
    importe_eur: 1000,
    muestra: [
      { licitacion_id: "a", fecha: "2025-02-01", importe_eur: 400 },
      { licitacion_id: "b", fecha: "2025-11-01", importe_eur: 300 },
      { licitacion_id: "c", fecha: "2025-11-02", importe_eur: null },
    ] as AnioPublico["muestra"],
    objetivos: [{ clave: "doble", importe_eur: 2000 }],
  };

  it("los contratos que no vienen uno a uno van debajo, y elegir objetivo no mueve la montaña", () => {
    const sin = levantarAnioPublico(ANIO, null);
    expect(sin.estratos).toHaveLength(2);
    expect(sin.altoResto).toBeCloseTo(sin.alto * 0.3);
    expect(sin.estratos[0].suelo).toBeCloseTo(sin.altoResto);
    expect(sin.altoObjetivo).toBeNull();
    const con = levantarAnioPublico(ANIO, 2000);
    expect(con.alto).toBeCloseTo(sin.alto);
    expect(con.altoObjetivo).toBeCloseTo(con.alto * 2);
  });

  it("dice lo ganado y, con objetivo, cuánto más es", () => {
    expect(llano(frasePrimerDia(ANIO, null))).toMatch(/^En 2025 ganaste 1\.?000 € en 4 contratos/);
    expect(llano(frasePrimerDia(ANIO, 2000))).toMatch(/Son 1\.?000 € más que en 2025\.$/);
    expect(llano(frasePrimerDia(ANIO, 500))).toMatch(/Son 500 € menos que en 2025\.$/);
    expect(llano(frasePrimerDia(ANIO, 1004))).toMatch(/lo mismo que en 2025\.$/);
    expect(llano(rotuloObjetivo(ANIO.objetivos![0], 2025))).toMatch(/^El doble, 2\.?000 €$/);
  });
});
