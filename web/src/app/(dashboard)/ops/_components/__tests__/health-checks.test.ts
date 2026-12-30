import { describe, expect, it } from "vitest";
import {
  componentesDeSalud,
  estadoComponente,
  estadoGlobal,
  type HealthResponse,
} from "../observabilidad/health-checks";

const SANO: HealthResponse = {
  status: "ok",
  db: "ok",
  redis: "ok",
  disk: "ok",
  schema_revision: "ok (v146_lic_organo_norm_index)",
  timestamp: "2026-10-09T01:42:30+00:00",
};
const { status: _status, ...SIN_STATUS } = SANO;

const QUIETO = { cargando: false, fallo: false };

describe("estadoGlobal", () => {
  it.each([
    ["ok cuando la API dice ok", SANO, QUIETO, "ok"],
    ["un degraded llega con HTTP 200", { ...SANO, status: "degraded", redis: "degraded" }, QUIETO, "degradado"],
    ["llamada caída", undefined, { cargando: false, fallo: true }, "error"],
    ["sin respuesta", undefined, QUIETO, "error"],
    ["mientras carga no afirma nada", undefined, { cargando: true, fallo: false }, "comprobando"],
    ["sin `status` y todo sano, lo deduce", SIN_STATUS, QUIETO, "ok"],
    ["sin `status` y la BD caída, lo deduce", { ...SIN_STATUS, db: "error" }, QUIETO, "degradado"],
  ])("%s", (_caso, health, consulta, esperado) => {
    expect(estadoGlobal(health, consulta)).toBe(esperado);
  });
});

describe("estadoComponente", () => {
  it.each([
    ["ok", "ok"],
    ["ok (v146_lic_organo_norm_index)", "ok"],
    ["connected", "ok"],
    ["degraded", "aviso"],
    ["low (120 MB free, min 500 MB)", "aviso"],
    ["behind (v140 < v146)", "aviso"],
    ["ahead (v147)", "aviso"],
    ["error", "error"],
    // No medir no es un fallo.
    ["unconfigured", "sin_dato"],
    ["unknown", "sin_dato"],
    ["", "sin_dato"],
    [undefined, "sin_dato"],
    [null, "sin_dato"],
  ])("%s → %s", (valor, esperado) => {
    expect(estadoComponente(valor)).toBe(esperado);
  });
});

describe("componentesDeSalud", () => {
  it("lista los componentes, con el esquema, y no lo que describe al servicio", () => {
    const componentes = componentesDeSalud({ ...SANO, schema_revision: "behind (v140 < v146)" });

    expect(componentes.map((c) => c.clave)).toEqual(["db", "redis", "disk", "schema_revision"]);
    expect(componentes[3]).toMatchObject({
      nombre: "Esquema de la base de datos",
      estado: "aviso",
      detalle: "behind (v140 < v146)",
    });
  });

  it("no inventa componentes que la respuesta no trae", () => {
    expect(componentesDeSalud({ status: "ok", db: "ok" }).map((c) => c.clave)).toEqual(["db"]);
    expect(componentesDeSalud(undefined)).toEqual([]);
  });
});
