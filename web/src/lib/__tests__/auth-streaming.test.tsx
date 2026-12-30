/**
 * La sesión no puede tirar el HTML de un límite de Suspense que aún no se ha
 * revelado.
 *
 * Una pantalla con prefetch en servidor llega en dos tiempos: el marco con su
 * esqueleto y, después, el cuerpo en un `<div hidden id="S:n">` con su `$RC(...)`.
 * `$RC` no revela en el acto: deja el límite en cola (`$~`) y el `$RV` que lo
 * revela espera al siguiente frame. Si mientras tanto `/auth/me` cambia el valor
 * de un contexto que alcanza ese límite, React no puede hidratarlo, descarta su
 * HTML y lo pinta de nuevo al lado de la copia oculta: IDs duplicados.
 *
 * Aquí se reproduce con el Fizz de verdad: el HTML sale de
 * `renderToReadableStream`, sus instrucciones se ejecutan sobre el DOM y el
 * `requestAnimationFrame` del que cuelga `$RV` se retiene para abrir la ventana
 * en la que llega la sesión.
 */
import { afterEach, expect, it, vi } from "vitest";
import * as React from "react";
import { act } from "react";
import { hydrateRoot, type Root } from "react-dom/client";
import { screen, waitFor } from "@testing-library/react";
import { renderToReadableStream } from "react-dom/server";
import { QueryClientProvider } from "@tanstack/react-query";
import { SessionProvider, useSession } from "@/lib/auth";
import { crearQueryClientDePrueba } from "@/test/query-client";
import { respuesta } from "@/test/respuesta-api";

/** La vista que llega tarde: lee su dato y la sesión, y lleva un id. */
function Vista({ dato }: { dato: Promise<string> }) {
  const texto = React.use(dato);
  const { user, isLoading } = useSession();
  return (
    <section id="vista">
      {texto}: {isLoading ? "comprobando sesión" : (user?.email ?? "sin sesión")}
    </section>
  );
}

/** Fuera del límite, como el menú de cuenta del rail: se hidrata en el acto. */
function Cuenta() {
  const { user, isLoading } = useSession();
  return <span data-testid="cuenta">{isLoading ? "…" : (user?.email ?? "anónimo")}</span>;
}

const pantalla = (dato: Promise<string>) => (
  <QueryClientProvider client={crearQueryClientDePrueba()}>
    <SessionProvider>
      <Cuenta />
      <main>
        <React.Suspense fallback={<p>cargando</p>}>
          <Vista dato={dato} />
        </React.Suspense>
      </main>
    </SessionProvider>
  </QueryClientProvider>
);

/**
 * El marco se lee antes de que el dato de la vista exista, así que el límite
 * sale pendiente y su contenido llega después, en un segmento oculto.
 */
async function htmlEnStreaming(): Promise<string> {
  const { promise, resolve } = Promise.withResolvers<string>();
  const lector = (await renderToReadableStream(pantalla(promise))).getReader();
  const decodificador = new TextDecoder();
  let html = decodificador.decode((await lector.read()).value);
  resolve("datos del ámbito");
  for (let trozo = await lector.read(); !trozo.done; trozo = await lector.read()) {
    html += decodificador.decode(trozo.value);
  }
  return html;
}

const idsDe = (selector: string) => [...document.querySelectorAll(selector)].map(({ id }) => id);
const idsDuplicados = () => idsDe("[id]").filter((id, i, todos) => todos.indexOf(id) !== i);
const segmentosOcultos = () => idsDe('div[hidden][id^="S:"]');

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

it("la sesión que llega antes de revelar un límite no descarta su HTML ni lo duplica", async () => {
  const html = await htmlEnStreaming();
  // Si React cambiara el formato, el escenario dejaría de existir: se diría aquí.
  expect(html).toContain('<template id="B:0">');
  expect(html).toContain('<div hidden id="S:0">');
  expect(html).toContain('$RC("B:0","S:0")');

  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (llamada: FrameRequestCallback) => frames.push(llamada));
  const me = Promise.withResolvers<Response>();
  vi.stubGlobal("fetch", () => me.promise);

  const raiz = document.createElement("div");
  raiz.innerHTML = html;
  document.body.appendChild(raiz);
  // `innerHTML` no ejecuta scripts; el navegador sí los ejecuta según llegan.
  for (const script of raiz.querySelectorAll("script")) {
    new Function(script.textContent ?? "")();
    script.remove();
  }
  // `$RC` ya ha pasado: el límite está en cola y su contenido, oculto aparte.
  expect((document.getElementById("B:0")?.previousSibling as Comment | null)?.data).toBe("$~");
  expect(segmentosOcultos()).toEqual(["S:0"]);
  const vistaDelServidor = document.getElementById("vista");
  expect(vistaDelServidor?.textContent).toBe("datos del ámbito: comprobando sesión");

  const errores = vi.spyOn(console, "error").mockImplementation(() => {});
  const erroresRecuperables = vi.fn();
  // Resuelta a ojos de `use`: el dato ya está en el cliente y no suspende.
  const dato = Object.assign(Promise.resolve("datos del ámbito"), {
    status: "fulfilled",
    value: "datos del ámbito",
  });
  let hidratada: Root | undefined;
  await act(async () => {
    hidratada = hydrateRoot(raiz, pantalla(dato), { onRecoverableError: erroresRecuperables });
  });
  expect(screen.getByTestId("cuenta")).toHaveTextContent("…");

  // Llega la sesión con el límite todavía sin revelar, y lo de fuera ya la pinta.
  me.resolve(respuesta(200, { user_id: 1, email: "ana@example.test", display_name: "Ana", is_admin: false }));
  await waitFor(() => expect(screen.getByTestId("cuenta")).toHaveTextContent("ana@example.test"));

  // El límite sigue esperando su revelación con el HTML del servidor.
  expect(idsDuplicados()).toEqual([]);
  expect(document.getElementById("B:0")).not.toBeNull();

  // Corre `$RV`: mueve el segmento a su sitio y pide a React que hidrate.
  await act(async () => {
    for (let i = 0; i < 5 && frames.length; i++) frames.splice(0).forEach((frame) => frame(performance.now()));
  });

  expect(segmentosOcultos()).toEqual([]);
  expect(idsDuplicados()).toEqual([]);
  expect(erroresRecuperables).not.toHaveBeenCalled();
  // Hidratado, no repintado: es el nodo del servidor, y ya lee la sesión.
  expect(document.getElementById("vista")).toBe(vistaDelServidor);
  expect(vistaDelServidor?.textContent).toBe("datos del ámbito: ana@example.test");

  // Servidor y cliente comparten proceso, y React avisa de «multiple renderers»:
  // es un artefacto del test. Cualquier otro error de consola sí cuenta.
  const otrosErrores = errores.mock.calls
    .map((argumentos) => argumentos.map(String).join(" "))
    .filter((mensaje) => !mensaje.includes("multiple renderers concurrently rendering the same context provider"));
  expect(otrosErrores).toEqual([]);

  await act(async () => hidratada?.unmount());
});
