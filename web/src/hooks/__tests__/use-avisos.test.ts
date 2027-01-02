import { describe, expect, it, vi } from "vitest";
import { cambiarActivaRegla, destinoDeAviso, type Aviso } from "@/hooks/use-avisos";
import { apiGet, apiMutate } from "@/lib/api-client";

vi.mock("@/lib/api-client", () => ({ apiGet: vi.fn(), apiMutate: vi.fn() }));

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
const RENOVACIONES = "/mi-pipeline?vista=renovaciones&meses=6&tecnologia=SAP";

describe("destinoDeAviso", () => {
  it.each<[string, Partial<Aviso>, string | null]>([
    [
      "un escalado, a la regla donde se confirma la revisión",
      { type: "rule_sin_revision", licitacion_id: "A/1" },
      "/mi-watchlist",
    ],
    ["un expediente, a su inspector", { licitacion_id: "PA-S 2026/000058" }, "/detalle?lic=PA-S%202026%2F000058"],
    ["si ya es oportunidad, a su ficha", { pursuit_id: 4, licitacion_id: "A/1" }, "/oportunidades/4"],
    [
      "una mención, a la conversación donde está",
      { type: "pursuit_mencion:81", pursuit_id: 4, licitacion_id: "A/1" },
      "/oportunidades/4?tab=conversacion",
    ],
    [
      "un comentario, también",
      { type: "pursuit_comentada:81", pursuit_id: 4, licitacion_id: "A/1" },
      "/oportunidades/4?tab=conversacion",
    ],
    [
      "un documento nuevo, a lo que cambió en el pliego, también si ya es oportunidad (CU-47)",
      { type: "licitacion_documento_nuevo:812", licitacion_id: "A/1", pursuit_id: 4 },
      "/detalle?lic=A%2F1&ficha=completa#ficha-cambios",
    ],
    [
      "la caducidad de un documento, al perfil de capacidad",
      { type: "documentacion_caduca:corriente_aeat|aeat:30:2026-11-10" },
      "/equipo?tab=organizacion#capacidad",
    ],
    [
      "los vencimientos de un segmento, al listado ya filtrado que trae el aviso",
      { type: "renovacion_segmento:9", rule_id: 3, destino: RENOVACIONES },
      RENOVACIONES,
    ],
    [
      "varias licitaciones de un mismo disparo, al Radar",
      { licitacion_id: "A/1", rule_id: 3, ids: [1, 2] },
      "/radar?alertas=1",
    ],
    ["una sola de un disparo, a su ficha", { licitacion_id: "A/1", rule_id: 3, ids: [1] }, "/detalle?lic=A%2F1"],
    ["sin expediente ni tipo conocido no inventa destino", {}, null],
  ])("%s", (_caso, aviso, destino) => {
    expect(destinoDeAviso({ ...BASE, ...aviso })).toBe(destino);
  });
});

describe("cambiarActivaRegla", () => {
  const editable = {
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
    max_ofertas_esperadas: 2,
    solo_relanzadas: true,
    ccaas: ["Andalucía", "Murcia"],
    provincias: ["Sevilla", "Murcia"],
    cpvs: ["72", "48"],
    tecnologias: ["SAP", "Oracle"],
    excluir_organos: ["ADIF"],
    excluir_cpvs: ["7226"],
    webhook_id: 5,
    organization_id: 7,
  };
  const regla = {
    ...editable,
    id: 3,
    active: true,
    visibility: "organization",
    equipo: { propia: true, suscrita: false },
    match_count: 0,
    email: null,
  };

  it("lee la regla y la reescribe entera con el nuevo estado", async () => {
    vi.mocked(apiGet).mockResolvedValue({ items: [regla] });
    await expect(cambiarActivaRegla(3, false, 7)).resolves.toBe("hecho");
    expect(apiGet).toHaveBeenCalledWith("/api/v1/watchlist/rules", { params: { query: { organization_id: 7 } } });
    expect(apiMutate).toHaveBeenCalledWith("PUT", "/api/v1/watchlist/rules/3", { ...editable, active: false });
  });

  it("una regla que dejó de compartirse se pausa sin el webhook que conserva", async () => {
    vi.mocked(apiGet).mockResolvedValue({ items: [{ ...regla, visibility: "private", equipo: null }] });
    await expect(cambiarActivaRegla(3, false, 7)).resolves.toBe("hecho");
    expect(vi.mocked(apiMutate).mock.calls[0]?.[2]).toMatchObject({ active: false, webhook_id: null });
  });

  it("silenciar una alerta de equipo cancela mi suscripción sin pausar la regla", async () => {
    const compartida = { ...regla, equipo: { propia: false, suscrita: true } };
    vi.mocked(apiGet).mockResolvedValue({ items: [compartida] });
    await expect(cambiarActivaRegla(3, false, 7)).resolves.toBe("baja");
    expect(apiMutate).toHaveBeenCalledExactlyOnceWith("PUT", "/api/v1/watchlist/rules/3/equipo", {
      accion: "baja",
      organization_id: 7,
    });
  });

  it("no escribe si la regla ya no existe o ya estaba así", async () => {
    vi.mocked(apiGet).mockResolvedValue({ items: [regla] });
    await expect(cambiarActivaRegla(99, false, 7)).resolves.toBe("no_existe");
    await expect(cambiarActivaRegla(3, true, 7)).resolves.toBe("sin_cambio");
    expect(apiMutate).not.toHaveBeenCalled();
  });
});
