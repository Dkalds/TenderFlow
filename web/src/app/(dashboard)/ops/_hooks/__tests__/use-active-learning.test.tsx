/** Las acciones de la cola por desacuerdo, vistas desde lo que llega a `POST /api/v1/feedback`. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { callMethod, callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { respuestaDeContrato } from "@/test/contrato";
import { conProveedores } from "@/test/proveedores";
import type { EtiquetaTaxonomia, QueueItem } from "../../_lib/active-learning";
import { useActiveLearning, type ActiveLearning } from "../use-active-learning";

const BASE = respuestaDeContrato("/api/v1/feedback/queue").items[0];

const COLA: QueueItem[] = [
  {
    ...BASE,
    id_externo: "EXP-SI",
    llm: { es_ti: true, confianza_es_ti: 0.9, familias: ["DESARROLLO", "SAP"], sin_evidencia: false },
  },
  {
    ...BASE,
    id_externo: "EXP-NO",
    llm: { es_ti: false, confianza_es_ti: 0.8, familias: [], sin_evidencia: false },
  },
  {
    ...BASE,
    id_externo: "EXP-SIN-RESPUESTA",
    llm: { es_ti: null, confianza_es_ti: null, familias: ["ORACLE"], sin_evidencia: false },
  },
];

const TAXONOMIA: EtiquetaTaxonomia[] = [
  { codigo: "SAP", etiqueta: "SAP", tipo: "fabricante" },
  { codigo: "RRHH_NOMINA", etiqueta: "RRHH y nómina", tipo: "categoria" },
];

const RESPUESTAS: Record<string, unknown> = {
  "/api/v1/feedback/queue": { items: COLA },
  "/api/v1/feedback/taxonomia": { etiquetas: TAXONOMIA },
  "/api/v1/feedback/model-info": { active: null, feedbacks_since_train: 0, history: [] },
};

/** Cada paso es una interacción: entre dos se vuelve a pintar. */
type Paso = (h: ActiveLearning) => void;

/** Monta el hook con la cola ya cargada y da los pasos. */
async function trasPasos(...pasos: Paso[]) {
  const fetchMock = vi.fn(async (...call: unknown[]) =>
    callMethod(call) === "POST"
      ? jsonResponse({ status: "ok", expediente: "x", stored_at: "t" }, 201)
      : jsonResponse(RESPUESTAS[callUrl(call).split("?")[0]] ?? {}),
  );
  vi.stubGlobal("fetch", fetchMock);
  const { result } = renderHook(() => useActiveLearning(), { wrapper: conProveedores() });
  await waitFor(() => expect(result.current.items).toHaveLength(3));
  for (const paso of pasos) act(() => paso(result.current));
  return { fetchMock, result };
}

afterEach(() => vi.unstubAllGlobals());

describe("useActiveLearning — cola por desacuerdo", () => {
  it("empieza por la estrategia de desacuerdo, con la taxonomía de la API", async () => {
    const { fetchMock, result } = await trasPasos();

    await waitFor(() => expect(result.current.taxonomia).toEqual(TAXONOMIA));
    expect(result.current.strategy).toBe("desacuerdo");
    expect(fetchMock.mock.calls.map((call) => callUrl(call))).toContain(
      "/api/v1/feedback/queue?strategy=desacuerdo&limit=20",
    );
  });

  it.each<[string, Paso[], object]>([
    [
      "aceptar la propuesta manda es_ti y las familias: la primera, principal",
      [(h) => h.acceptLlmProposal("EXP-SI")],
      { expediente: "EXP-SI", relevante: true, tecnologia: "DESARROLLO", tecnologias_secundarias: ["SAP"] },
    ],
    [
      "aceptar un «no es TI» manda relevante=false sin familias",
      [(h) => h.acceptLlmProposal("EXP-NO")],
      { expediente: "EXP-NO", relevante: false },
    ],
    [
      // El segundo paso es el testigo: cuando llega su POST, el de la
      // aceptación ya habría llegado antes.
      "sin respuesta del LLM sobre si es TI, aceptar no envía nada",
      [(h) => h.acceptLlmProposal("EXP-SIN-RESPUESTA"), (h) => h.markTiWithoutFamily("EXP-NO")],
      { expediente: "EXP-NO", relevante: true },
    ],
    [
      "«es TI, sin familia» no manda tecnologías aunque el LLM las propusiera",
      [(h) => h.markTiWithoutFamily("EXP-SIN-RESPUESTA")],
      { expediente: "EXP-SIN-RESPUESTA", relevante: true },
    ],
    [
      "editar la propuesta y confirmar manda la primera de principal y el resto de secundarias",
      [
        (h) => h.toggleTech("EXP-SI", "SAP"),
        (h) => h.toggleTech("EXP-SI", "CLOUD_INFRA"),
        (h) => h.confirmLabel("EXP-SI"),
      ],
      { expediente: "EXP-SI", relevante: true, tecnologia: "DESARROLLO", tecnologias_secundarias: ["CLOUD_INFRA"] },
    ],
    [
      "sin propuesta, la familia se elige de la taxonomía",
      [(h) => h.toggleTech("EXP-NO", "RRHH_NOMINA"), (h) => h.confirmLabel("EXP-NO")],
      { expediente: "EXP-NO", relevante: true, tecnologia: "RRHH_NOMINA" },
    ],
  ])("%s", async (_caso, pasos, cuerpo) => {
    const { fetchMock } = await trasPasos(...pasos);

    const envios = () => fetchMock.mock.calls.filter((call) => callMethod(call) === "POST");
    await waitFor(() => expect(envios()).not.toHaveLength(0));
    expect(envios().map((call) => [callUrl(call), JSON.parse(String((call[1] as RequestInit).body))])).toEqual([
      ["/api/v1/feedback", cuerpo],
    ]);
  });

  it.each<[string, Paso[], string, string[]]>([
    ["arranca con la propuesta del LLM", [], "EXP-SI", ["DESARROLLO", "SAP"]],
    ["arranca vacía si el LLM no propuso familias", [], "EXP-NO", []],
    [
      "suma dos cambios seguidos, antes de volver a pintar",
      [
        (h) => {
          h.toggleTech("EXP-NO", "RRHH_NOMINA");
          h.toggleTech("EXP-NO", "SAP");
        },
      ],
      "EXP-NO",
      ["RRHH_NOMINA", "SAP"],
    ],
    [
      "pone de principal el chip del modelo que se pulsa",
      [(h) => h.selectTech("EXP-SI", "SAP", false)],
      "EXP-SI",
      ["SAP", "DESARROLLO"],
    ],
    ["al limpiar queda vacía, no vuelve a la propuesta", [(h) => h.clearSelection("EXP-SI")], "EXP-SI", []],
  ])("la selección %s", async (_caso, pasos, expediente, esperada) => {
    const { result } = await trasPasos(...pasos);

    expect(result.current.seleccionDe(expediente)).toEqual(esperada);
  });
});
