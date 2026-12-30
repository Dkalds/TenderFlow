/** Cuándo `consumeStream` suelta la conexión SSE por su cuenta, sin que el servidor la cierre. */
import { describe, expect, it, vi } from "vitest";
import { consumeStream, MAX_SSE_LINE_LENGTH } from "@/lib/ask-stream";

/** Una conexión que manda `trozos` y se queda abierta. */
function sseAbierto(...trozos: string[]) {
  const cancelar = vi.fn();
  const cuerpo = new ReadableStream<Uint8Array>({
    start: (controller) => trozos.forEach((trozo) => controller.enqueue(new TextEncoder().encode(trozo))),
    cancel: cancelar,
  });
  return { cancelar, respuesta: new Response(cuerpo, { headers: { "content-type": "text/event-stream" } }) };
}

describe("consumeStream cancela el lector", () => {
  it("al recibir [DONE], con la respuesta entregada", async () => {
    const { cancelar, respuesta } = sseAbierto('data: {"text": "Hola"}\n\ndata: [DONE]\n\n');
    const onToken = vi.fn();

    expect((await consumeStream(respuesta, { onToken })).answer).toBe("Hola");
    expect(onToken.mock.calls).toEqual([["Hola"]]);
    await vi.waitFor(() => expect(cancelar).toHaveBeenCalledTimes(1));
  });

  const MEDIA = "a".repeat(Math.ceil((MAX_SSE_LINE_LENGTH + 16) / 2));
  it.each([
    ["sin salto que va llegando a trozos", [`data: ${MEDIA}`, MEDIA]],
    ["terminada en salto", [`data: ${"b".repeat(MAX_SSE_LINE_LENGTH + 1)}\n`]],
  ])("y aborta con un error claro ante una línea %s que supera el tope", async (_caso, trozos) => {
    const { cancelar, respuesta } = sseAbierto(...trozos);

    await expect(consumeStream(respuesta, { onToken: vi.fn() })).rejects.toThrow(/tamaño máximo/i);
    await vi.waitFor(() => expect(cancelar).toHaveBeenCalledTimes(1));
  });
});
