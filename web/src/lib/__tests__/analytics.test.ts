/**
 * Las promesas de `lib/analytics.ts`: nombres y propiedades tipados (los
 * `@ts-expect-error` fallan en `tsc` si el tipo deja de proteger), nada fuera de
 * la allowlist sale del proceso, y la telemetría nunca tumba a quien la llama.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

vi.mock("@vercel/analytics", () => ({ track: vi.fn() }));

import { track } from "@vercel/analytics";
import { dimensionesDeDescarga, primeraVez, registrarEvento, PROPIEDADES_PERMITIDAS } from "@/lib/analytics";

const trackMock = vi.mocked(track);

beforeEach(() => {
  trackMock.mockReset();
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("registrarEvento", () => {
  it.each([
    {
      caso: "propiedades fuera de la allowlist",
      evento: "radar_triaje",
      propiedades: { accion: "descartar", id_externo: "PA-S 2026/000058", email: "cliente@empresa.es" },
      sale: { accion: "descartar" },
    },
    {
      caso: "valores que no son strings cortos",
      evento: "espacio_abierto",
      propiedades: { espacio: "radar", origen: "x".repeat(200) },
      sale: { espacio: "radar" },
    },
  ] as const)("descarta $caso aunque el tipo se haya esquivado", ({ evento, propiedades, sale }) => {
    registrarEvento(evento, propiedades as never);
    expect(trackMock.mock.calls).toEqual([[evento, sale]]);
  });

  it("no propaga si `track` revienta: un bloqueador no tumba la mutación", () => {
    trackMock.mockImplementation(() => {
      throw new Error("blocked by client");
    });
    expect(() => registrarEvento("licitacion_seguida", { accion: "seguir" })).not.toThrow();
  });

  it("rechaza en compilación un evento o un valor que no existen", () => {
    // @ts-expect-error nombre de evento inventado: un typo no puede compilar.
    registrarEvento("radar_triage", { accion: "descartar" });
    // @ts-expect-error "borrar" no es una acción del triaje del Radar.
    registrarEvento("radar_triaje", { accion: "borrar" });
  });

  it("el catálogo es pequeño y todo evento declara alguna propiedad", () => {
    // Acuerdo de producto: pasar de aquí obliga a hablar de qué evento se retira.
    expect(Object.keys(PROPIEDADES_PERMITIDAS).length).toBeLessThanOrEqual(22);
    expect(Object.values(PROPIEDADES_PERMITIDAS).filter((propiedades) => propiedades.length < 1)).toEqual([]);
  });
});

describe("dimensionesDeDescarga", () => {
  it.each([
    ["saca formato y recurso", "/api/v1/exports/download?format=csv", "csv", "exports/download"],
    [
      "no deja pasar la query, donde van los filtros del usuario",
      "/api/v1/exports/download?format=xlsx&q=SAP%20Ayuntamiento&organo=Madrid",
      "xlsx",
      "exports/download",
    ],
    [
      "descarta los segmentos que parecen identificadores",
      "/api/v1/licitaciones/PA-S%202026%2F000058/export?format=csv",
      "csv",
      "licitaciones/export",
    ],
    ["marca como `otro` un formato ausente", "/api/v1/exports/download", "otro", "exports/download"],
    ["marca como `otro` un formato desconocido", "/api/v1/exports/download?format=pdf", "otro", "exports/download"],
    ["reconoce la ficha de oportunidad, sin su id", "/api/v1/pursuits/4821/ficha.pdf", "pdf_oportunidad", "pursuits"],
    ["reconoce el CSV para el CRM", "/api/v1/exports/crm?organization_id=21", "crm", "exports/crm"],
    ["nunca devuelve un recurso vacío", "/12345?format=csv", "csv", "otro"],
  ])("%s", (_caso, url, formato, recurso) => {
    expect(dimensionesDeDescarga(url)).toEqual({ formato, recurso });
  });
});

describe("primeraVez", () => {
  it("dice `si` una sola vez por navegador, y cuenta cada marca por separado", () => {
    expect(primeraVez("pursuit")).toBe("si");
    expect(primeraVez("pursuit")).toBe("no");
    expect(primeraVez("regla")).toBe("si");
  });

  it("responde `desconocido` si no puede sellar: inflar la activación es peor", () => {
    // Se sustituye el objeto entero: el Storage de jsdom es un Proxy y un espía
    // sobre `setItem` no se instala. Lee vacío y revienta al escribir, como el modo privado.
    vi.stubGlobal("localStorage", {
      getItem: () => null,
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    });
    expect(primeraVez("pursuit")).toBe("desconocido");
  });
});

describe("registrarEvento · a la API", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    document.cookie = "csrf_token=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("con sesión manda el evento ya filtrado, con CSRF y keepalive", () => {
    document.cookie = "csrf_token=tok%2B1";
    registrarEvento("espacio_abierto", { espacio: "radar", email: "ana@example.com" } as never);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/telemetria/eventos");
    expect(init).toMatchObject({ keepalive: true, headers: { "X-CSRF-Token": "tok+1" } });
    expect(JSON.parse(String(init?.body))).toEqual({ evento: "espacio_abierto", propiedades: { espacio: "radar" } });
    expect(trackMock).toHaveBeenCalled();
  });

  it("sin sesión no la llama: la ruta respondería 401", () => {
    registrarEvento("espacio_abierto", { espacio: "radar", origen: "rail" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("un fallo de red no propaga ni impide `track`", async () => {
    document.cookie = "csrf_token=tok";
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    expect(() => registrarEvento("espacio_abierto", { espacio: "radar", origen: "rail" })).not.toThrow();
    await Promise.resolve();
    expect(trackMock).toHaveBeenCalled();
  });
});
