import { describe, expect, it } from "vitest";
import { PLAZOS } from "@/lib/plazo-licitaciones";
import { finDeSemana } from "../calendario";
import { DE_ENTRADA } from "../entrada";
import { estadoDeConsulta } from "../estado";
import { diaNumero, pasa } from "../filtros";
import { agrupar, gruposDe, mediana, semanaDeCierre } from "../grupos";
import { alPulsar, escribirOrden, leerOrden, ordenar } from "../orden";
import { fila, FILAS, HOY, ids, LUGARES, rotulo } from "./fixtures";

const ORDEN_INICIAL = DE_ENTRADA.abiertas.orden;
const dia = (iso: string) => diaNumero(iso)!;

describe("ordenar", () => {
  it("por defecto, el mejor Score primero y lo que no lo tiene al final", () => {
    expect(ids(ordenar(FILAS, ORDEN_INICIAL, rotulo))).toBe("abdc");
  });

  it("lo que no trae el dato va al final en los dos sentidos", () => {
    expect(ids(ordenar(FILAS, [{ por: "importe", desc: false }], rotulo))).toBe("dabc");
    expect(ids(ordenar(FILAS, [{ por: "importe", desc: true }], rotulo))).toBe("badc");
  });

  it("las cifras, como cifras: el 3% antes que el 3,5%", () => {
    const filas = [4, 4.75, 3, 3.5].map((pct, i) => fila("abcd"[i], { garantia_definitiva_pct: pct }));
    expect(ids(ordenar(filas, [{ por: "garantia", desc: false }], rotulo))).toBe("cdab");
    expect(ids(ordenar(filas, [{ por: "garantia", desc: true }], rotulo))).toBe("badc");
  });

  it("por varias columnas, y a igualdad lo que antes cierra", () => {
    expect(ids(ordenar(FILAS, [{ por: "ccaa", desc: false }], rotulo))).toBe("acbd");
    const orden = [
      { por: "ccaa", desc: false },
      { por: "score", desc: false },
    ] as const;
    expect(ids(ordenar(FILAS, orden, rotulo))).toBe("acbd");
    const empate = [
      fila("z", { score: 50, fecha_limite: "2027-02-01" }),
      fila("y", { score: 50, fecha_limite: "2027-01-01" }),
    ];
    expect(ids(ordenar(empate, ORDEN_INICIAL, rotulo))).toBe("yz");
  });

  it("el mismo día, primero la que antes cierra, y sin hora publicada al final", () => {
    const delDia = [
      fila("s", { fecha_limite: "2027-01-05" }),
      fila("t", { fecha_limite: "2027-01-05T17:00:00Z" }),
      fila("m", { fecha_limite: "2027-01-05T09:00:00Z" }),
    ];
    expect(ids(ordenar(delDia, [{ por: "cierre", desc: false }], rotulo))).toBe("mts");
  });

  it("cada clic: su sentido natural, el contrario y vuelta al de siempre", () => {
    const uno = alPulsar(ORDEN_INICIAL, "importe", false, "abiertas");
    expect(escribirOrden(uno)).toBe("importe.desc");
    const dos = alPulsar(uno, "importe", false, "abiertas");
    expect(escribirOrden(dos)).toBe("importe");
    expect(alPulsar(dos, "importe", false, "abiertas")).toBe(ORDEN_INICIAL);
    expect(alPulsar(dos, "importe", false, "cerradas")).toBe(DE_ENTRADA.cerradas.orden);
    expect(escribirOrden(alPulsar(uno, "cierre", true, "abiertas"))).toBe("importe.desc,cierre");
  });

  it.each(PLAZOS)("entre las %s, un clic en la columna que ya ordena de entrada cambia el orden", (plazo) => {
    const [{ por }] = DE_ENTRADA[plazo].orden;
    expect(alPulsar(DE_ENTRADA[plazo].orden, por, false, plazo)).toEqual([{ por, desc: false }]);
  });

  it("entre las cerradas, a igualdad, lo que cerró hace menos", () => {
    const pasadas = [
      fila("v", { ccaa: "Aragón", fecha_limite: "2025-03-01" }),
      fila("s", { ccaa: "Aragón", fecha_limite: null }),
      fila("n", { ccaa: "Aragón", fecha_limite: "2026-11-01" }),
    ];
    expect(ids(ordenar(pasadas, [{ por: "ccaa", desc: false }], rotulo, "cerradas"))).toBe("nvs");
    expect(ids(ordenar(pasadas, DE_ENTRADA.cerradas.orden, rotulo, "cerradas"))).toBe("nvs");
  });

  it("los textos que solo cambian en tildes o mayúsculas empatan, y decide lo que viene detrás", () => {
    const iguales = [
      fila("a", { organo_contratacion: "ÁLAVA", importe: 2 }),
      fila("b", { organo_contratacion: "Álava", importe: 3 }),
      fila("c", { organo_contratacion: "Zamora", importe: 9 }),
      fila("d", { organo_contratacion: "alava", importe: 1 }),
    ];
    const orden = [
      { por: "organo", desc: false },
      { por: "importe", desc: true },
    ] as const;
    expect(ids(ordenar(iguales, orden, rotulo))).toBe("badc");
  });

  it("la URL ignora las columnas que no existen", () => {
    expect(leerOrden("importe.desc,nada,cierre", ["importe", "cierre"])).toEqual([
      { por: "importe", desc: true },
      { por: "cierre", desc: false },
    ]);
    expect(leerOrden("nada", ["importe"])).toEqual([]);
    expect(leerOrden(null, ["importe"])).toEqual([]);
  });
});

describe("agrupar", () => {
  it("la mediana es la del centro, y la media de los dos si son pares", () => {
    expect(mediana(FILAS)).toBe(100_000);
    expect(mediana(FILAS.slice(0, 2))).toBe(175_000);
    expect(mediana([fila("x")])).toBeNull();
  });

  it("las semanas van de lunes a domingo", () => {
    expect(finDeSemana(HOY)).toBe(dia("2027-01-03"));
    expect(finDeSemana(dia("2027-01-03"))).toBe(dia("2027-01-03"));
    expect(finDeSemana(dia("2027-01-04"))).toBe(dia("2027-01-10"));
  });

  it("por cierre: hoy, esta semana, las siguientes y luego por meses", () => {
    const titulos = agrupar(FILAS, "cierre", HOY, rotulo).map((g) => [g.titulo, ids(g.filas)]);
    expect(titulos).toEqual([
      ["Cierran hoy", "d"],
      ["Del 4 al 10 ene", "a"],
      ["Del 11 al 17 ene", "b"],
      ["En marzo de 2027", "c"],
    ]);
    // El primer cierre lo dice ya el título.
    expect(agrupar(FILAS, "cierre", HOY, rotulo)[0].primerCierre).toBeNull();
    expect(semanaDeCierre(HOY + 2, HOY)[1]).toBe("Esta semana, hasta el 3 ene");
    expect(semanaDeCierre(dia("2027-01-28"), dia("2027-01-10"))[1]).toBe("Del 25 al 31 ene");
    expect(semanaDeCierre(dia("2027-02-26"), dia("2027-02-10"))[1]).toBe("Del 22 al 28 feb");
    expect(semanaDeCierre(dia("2027-03-31"), dia("2027-03-10"))[1]).toBe("Del 29 mar al 4 abr");
  });

  it("las cerradas, por cierre: lo último antes, por meses, y por años lo de hace más", () => {
    const pasadas = ["2024-06-01", "2026-12-20", "2025-05-02", null, "2026-12-31", "2026-02-10", "2023-01-15"].map(
      (fecha_limite, i) => fila(String(i), { fecha_limite, estado: "RES" }),
    );
    const grupos = agrupar(pasadas, "cierre", HOY, rotulo, "cerradas");
    expect(grupos.map((g) => g.titulo)).toEqual([
      "Cerraron hoy",
      "Cerraron en diciembre",
      "Cerraron en febrero",
      "Cerraron en mayo de 2025",
      "Cerraron en 2024",
      "Cerraron en 2023",
      "Sin fecha de cierre",
    ]);
    const { solo, filas } = grupos[1];
    expect(pasadas.filter((f) => pasa(f, solo!(estadoDeConsulta("").filtros)))).toEqual(filas);
  });

  it("un grupo solo anuncia el próximo cierre de lo que sigue abierto", () => {
    const mezcladas = [
      fila("p", { ccaa: "Aragón", fecha_limite: "2026-01-10" }),
      fila("r", { ccaa: "Aragón", fecha_limite: "2027-01-02", estado: "RES" }),
      fila("q", { ccaa: "Aragón", fecha_limite: "2027-01-09" }),
    ];
    expect(agrupar(mezcladas, "ccaa", HOY, rotulo, "todas")[0].primerCierre).toBe(dia("2027-01-09"));
    expect(agrupar(mezcladas, "ccaa", HOY, rotulo, "cerradas")[0].primerCierre).toBeNull();
  });

  it("solo se agrupa por lo que trae lo que se enseña", () => {
    expect(gruposDe("abiertas")).toContain("score");
    expect(gruposDe("abiertas")).not.toContain("adjudicatario");
    expect(gruposDe("cerradas")).toContain("adjudicatario");
    expect(gruposDe("cerradas")).not.toContain("score");
  });

  it("una licitación con dos tecnologías sale en las dos, y lo que no la tiene al final", () => {
    const grupos = agrupar(FILAS, "tecnologia", HOY, rotulo);
    expect(grupos.map((g) => `${g.clave}:${ids(g.filas)}`)).toEqual(["SAP:ab", "MICROSOFT:c", "ORACLE:a", "-:d"]);
    expect(grupos[0]).toMatchObject({ mediana: 175_000, primerCierre: dia("2027-01-05"), calientes: 1 });
  });

  it("por importe, de lo más grande a lo que no lo publica", () => {
    expect(agrupar(FILAS, "importe", HOY, rotulo).map((g) => [g.titulo, ids(g.filas)])).toEqual([
      ["De 100 a 500 mil €", "ab"],
      ["Menos de 100 mil €", "d"],
      ["Sin importe", "c"],
    ]);
  });

  it.each(["tecnologia", "ccaa", "importe", "cierre", "organo"] as const)(
    "«Ver solo» un grupo por %s deja justo sus licitaciones, haya los filtros que haya",
    (por) => {
      for (const consulta of [
        "",
        "importe_min=50000&sin_importe=1",
        "importe_max=150000&tecnologia=SAP,MICROSOFT",
        "ccaa=Madrid&provincia=Barcelona",
        "ccaa=Cataluña&provincia=Barcelona&vacios=provincia",
        "ccaa=Madrid&provincia=Barcelona&vacios=provincia",
        "provincia=Girona,Madrid",
        "vacios=provincia",
      ]) {
        const { filtros } = estadoDeConsulta(consulta);
        for (const todas of [FILAS, LUGARES]) {
          const salen = todas.filter((f) => pasa(f, filtros));
          for (const { clave, solo, filas } of agrupar(salen, por, HOY, rotulo)) {
            const quedan = solo && ids(todas.filter((f) => pasa(f, solo(filtros))));
            if (solo) expect([consulta, clave, quedan]).toEqual([consulta, clave, ids(filas)]);
          }
        }
      }
    },
  );

  it("no ofrece «Ver solo» donde ningún filtro lo diría", () => {
    expect(agrupar(FILAS, "score", HOY, rotulo).every((g) => g.solo === null)).toBe(true);
    expect(agrupar(FILAS, "importe", HOY, rotulo).map((g) => g.solo !== null)).toEqual([true, true, false]);
  });
});
