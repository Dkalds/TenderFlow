/** Estadísticas de etiquetado (`GET /feedback/stats`), que pintan a la vez dos vistas de /ops. */
import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { useFeedbackStats } from "@/hooks/use-feedback";
import { feedbackKeys } from "@/lib/query-keys";
import { limpiar, montar, pedidas, servir } from "./entorno";
import { jsonResponse } from "./fetch-call";

afterEach(limpiar);

describe("useFeedbackStats", () => {
  it("las dos vistas de /ops comparten una sola petición y la clave del registro", async () => {
    const stats = { total: 120, positivos: 70, negativos: 50, last_feedback_at: "2026-09-01" };
    const fetchMock = servir(() => stats);

    const { client, result } = montar(() => [useFeedbackStats().data, useFeedbackStats().data]);
    await waitFor(() => expect(result.current).toEqual([stats, stats]));

    expect(pedidas(fetchMock)).toEqual(["GET /api/v1/feedback/stats"]);
    expect(client.getQueryData(feedbackKeys.stats)).toEqual(stats);
  });

  it("un campo ausente llega como ausente, no como cero", async () => {
    servir(() => ({ total: 0 }));

    const { result } = montar(() => useFeedbackStats());

    await waitFor(() => expect(result.current.data).toStrictEqual({ total: 0 }));
  });

  it("un fallo del endpoint se propaga como error, sin dato a medias", async () => {
    servir(() => jsonResponse({ detail: "caído" }, 503));

    const { result } = montar(() => useFeedbackStats());
    await waitFor(() => expect(result.current.isError).toBe(true));

    expect(result.current.data).toBeUndefined();
    expect(result.current.error).toMatchObject({ message: "caído" });
  });
});
