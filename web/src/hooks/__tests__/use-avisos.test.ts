import { describe, it, expect, vi, afterEach } from "vitest";

const { apiGet, apiMutate } = vi.hoisted(() => ({ apiGet: vi.fn(), apiMutate: vi.fn() }));
vi.mock("@/lib/api-client", () => ({ apiGet, apiMutate }));

import { cambiarActivaRegla, destinoDeAviso, type Aviso } from "@/hooks/use-avisos";

const BASE: Aviso = {
  id: 1,
  created_at: null,
  type: "watchlist_rule",
  title: "Aviso",
  body: null,
  licitacion_id: null,
  rule_id: null,
  pursuit_id: null,
  read: false,
};

afterEach(() => {
  apiGet.mockReset();
  apiMutate.mockReset();
});

describe("destinoDeAviso", () => {
  it("un escalado lleva a la regla donde se confirma la revisión", () => {
    expect(destinoDeAviso({ ...BASE, type: "rule_sin_revision", licitacion_id: "A/1" })).toBe("/mi-watchlist");
  });

  it("prefiere la ficha de la oportunidad al inspector del expediente", () => {
    expect(destinoDeAviso({ ...BASE, pursuit_id: 4, licitacion_id: "A/1" })).toBe("/oportunidades/4");
    expect(destinoDeAviso({ ...BASE, licitacion_id: "PA-S 2026/000058" })).toBe("/detalle?lic=PA-S%202026%2F000058");
  });

  it("un documento nuevo lleva a lo que cambió en el pliego, también si ya es oportunidad (CU-47)", () => {
    const aviso = { ...BASE, type: "licitacion_documento_nuevo:812", licitacion_id: "A/1", pursuit_id: 4 };
    expect(destinoDeAviso(aviso)).toBe("/detalle?lic=A%2F1&ficha=completa#ficha-cambios");
  });

  it("lleva la caducidad de un documento al perfil de capacidad", () => {
    const aviso = { ...BASE, type: "documentacion_caduca:corriente_aeat|aeat:30:2026-11-10" };
    expect(destinoDeAviso(aviso)).toBe("/equipo?tab=organizacion#capacidad");
  });

  it("lleva los vencimientos de un segmento al listado ya filtrado que trae el aviso", () => {
    const destino = "/mercado?vista=renovaciones&meses=6&tecnologia=SAP";
    expect(destinoDeAviso({ ...BASE, type: "renovacion_segmento:9", rule_id: 3, destino })).toBe(destino);
  });

  it("varias licitaciones de un mismo disparo se revisan en el Radar; una sola, en su ficha", () => {
    const aviso = { ...BASE, licitacion_id: "A/1", rule_id: 3 };
    expect(destinoDeAviso({ ...aviso, ids: [1, 2] })).toBe("/radar?alertas=1");
    expect(destinoDeAviso({ ...aviso, ids: [1] })).toBe("/detalle?lic=A%2F1");
  });

  it("un aviso sin expediente ni tipo conocido no inventa destino", () => {
    expect(destinoDeAviso(BASE)).toBeNull();
  });
});

describe("cambiarActivaRegla", () => {
  const regla = {
    id: 3,
    nombre: null,
    keyword: "SAP",
    cpv: "72",
    min_importe: null,
    ccaa: null,
    frequency: "weekly",
    active: true,
    tecnologia: "SAP",
    organo: null,
    procedimiento: null,
    tipo_contrato: null,
    banda_min: "Atractiva",
    plazo_min_dias: 10,
    max_importe: 500000,
    provincia: "Sevilla",
    cierre_desde: null,
    cierre_hasta: "2027-12-31",
    ccaas: ["Andalucía", "Murcia"],
    provincias: ["Sevilla", "Murcia"],
    cpvs: ["72", "48"],
    tecnologias: ["SAP", "Oracle"],
    excluir_organos: ["ADIF"],
    excluir_cpvs: ["7226"],
    webhook_id: 5,
    organization_id: 7,
    visibility: "organization",
    equipo: { propia: true, suscrita: false },
    match_count: 0,
    email: null,
  };

  it("lee la regla y la reescribe entera con el nuevo estado", async () => {
    apiGet.mockResolvedValue({ items: [regla] });
    await expect(cambiarActivaRegla(3, false, 7)).resolves.toBe("hecho");
    expect(apiGet).toHaveBeenCalledWith("/api/v1/watchlist/rules", {
      params: { query: { organization_id: 7 } },
    });
    expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/watchlist/rules/3", {
      nombre: null,
      keyword: "SAP",
      cpv: "72",
      min_importe: null,
      ccaa: null,
      frequency: "weekly",
      tecnologia: "SAP",
      organo: null,
      procedimiento: null,
      tipo_contrato: null,
      banda_min: "Atractiva",
      plazo_min_dias: 10,
      max_importe: 500000,
      provincia: "Sevilla",
      cierre_desde: null,
      cierre_hasta: "2027-12-31",
      ccaas: ["Andalucía", "Murcia"],
      provincias: ["Sevilla", "Murcia"],
      cpvs: ["72", "48"],
      tecnologias: ["SAP", "Oracle"],
      excluir_organos: ["ADIF"],
      excluir_cpvs: ["7226"],
      webhook_id: 5,
      active: false,
      organization_id: 7,
    });
  });

  it("una regla que dejó de compartirse se pausa sin el webhook que conserva", async () => {
    apiGet.mockResolvedValue({ items: [{ ...regla, visibility: "private", equipo: null }] });
    await expect(cambiarActivaRegla(3, false, 7)).resolves.toBe("hecho");
    expect(apiMutate.mock.calls[0][2]).toMatchObject({ active: false, webhook_id: null });
  });

  it("silenciar una alerta de equipo cancela mi suscripción sin pausar la regla", async () => {
    const compartida = { ...regla, equipo: { propia: false, suscrita: true } };
    apiGet.mockResolvedValue({ items: [compartida] });
    await expect(cambiarActivaRegla(3, false, 7)).resolves.toBe("baja");
    expect(apiMutate).toHaveBeenCalledExactlyOnceWith("PUT", "/api/v1/watchlist/rules/3/equipo", {
      accion: "baja",
      organization_id: 7,
    });
  });

  it("no escribe si la regla ya no existe o ya estaba así", async () => {
    apiGet.mockResolvedValue({ items: [regla] });
    await expect(cambiarActivaRegla(99, false, 7)).resolves.toBe("no_existe");
    await expect(cambiarActivaRegla(3, true, 7)).resolves.toBe("sin_cambio");
    expect(apiMutate).not.toHaveBeenCalled();
  });
});
