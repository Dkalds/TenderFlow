import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import {
  COMMENTS_PAGE_SIZE,
  useAddPursuitComment,
  useDeletePursuitComment,
  usePursuitComments,
} from "@/hooks/use-pursuit-comments";
import { pursuitCommentKeys, pursuitKeys } from "@/lib/query-keys";
import { cuerpos, elegirOrganizacion, invalidadasPor, limpiar, montar, org, pedidas, servir } from "./entorno";
import { callMethod, jsonResponse } from "./fetch-call";

const comment = { id: 3, pursuit_id: 7, author_name: "Ana", body: "hola", can_delete: true };

beforeEach(() => elegirOrganizacion(1));
afterEach(limpiar);

describe("comentarios de una oportunidad", () => {
  it("pide el hilo en la organización activa y con el tamaño de página", async () => {
    const fetchMock = servir(() => ({ items: [comment], total: 1 }), [org(1)]);

    const { result } = montar(() => usePursuitComments(7));
    await waitFor(() => expect(result.current.data?.items?.[0]?.body).toBe("hola"));

    const [url, ...resto] = pedidas(fetchMock, "/comments");
    expect(resto).toEqual([]);
    expect(url).toContain("GET /api/v1/pursuits/7/comments?");
    expect(url).toContain("organization_id=1");
    expect(url).toContain(`limit=${COMMENTS_PAGE_SIZE}`);
  });

  it("sin oportunidad no pide nada", () => {
    const fetchMock = servir(() => ({}), [org(1)]);

    const { result } = montar(() => usePursuitComments(null));

    expect(result.current.fetchStatus).toBe("idle");
    expect(pedidas(fetchMock, "/comments")).toEqual([]);
  });

  it("publicar manda la clave de idempotencia en la cabecera e invalida hilo, detalle y listado, nada más", async () => {
    const fetchMock = servir(() => jsonResponse(comment, 201), [org(1)]);
    const { client, result } = montar(() => useAddPursuitComment(7));
    const afectadas = [
      [...pursuitCommentKeys.thread(7), 1],
      [...pursuitKeys.detail("7"), 1],
      [...pursuitKeys.list({}), 1],
    ];
    const ajenas = [[...pursuitKeys.detail("8"), 1], pursuitKeys.adjuntosPolitica];

    expect(
      await invalidadasPor(client, [...afectadas, ...ajenas], async () => {
        expect((await result.current.mutateAsync({ body: "hola", idempotencyKey: "draft-1" })).id).toBe(3);
      }),
    ).toEqual(afectadas);

    expect(pedidas(fetchMock, "/comments")).toEqual(["POST /api/v1/pursuits/7/comments?organization_id=1"]);
    const post = fetchMock.mock.calls.find((call) => callMethod(call) === "POST");
    expect(new Headers(post?.[1]?.headers).get("X-Idempotency-Key")).toBe("draft-1");
    // En el cuerpo la API la rechazaría (`extra="forbid"`).
    expect(cuerpos(fetchMock, "POST")).toEqual([{ body: "hola" }]);
  });

  it("borrar acepta el 204 sin cuerpo", async () => {
    const fetchMock = servir(() => new Response(null, { status: 204 }), [org(1)]);

    const { result } = montar(() => useDeletePursuitComment(7));

    await expect(result.current.mutateAsync(3)).resolves.toBeUndefined();
    expect(pedidas(fetchMock, "/comments")).toEqual(["DELETE /api/v1/pursuits/7/comments/3?organization_id=1"]);
  });
});
