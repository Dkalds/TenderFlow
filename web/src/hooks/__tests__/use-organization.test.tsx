/**
 * Qué organización queda activa cuando nadie ha elegido una. `GET /organizations`
 * pone la personal primero, y el trabajo compartido vive en el equipo.
 */
import { hydrateRoot } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { act, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import {
  olvidarOrganizacionPorDefecto,
  organizacionPorDefecto,
  organizacionResuelta,
  useActiveOrganizationId,
  useOrganizationMembers,
  useOrganizations,
  useOrganizationStore,
  usePuedeEscribir,
  useRolActivo,
} from "@/hooks/use-organization";
import { conProveedores } from "@/test/proveedores";
import { elegirOrganizacion, montar, org, servir } from "./entorno";

const ORGANIZACIONES = [org(9, true), org(21)];
const recordada = () => useOrganizationStore.getState().ultimaPorDefecto;
const servirListado = (listado: unknown) => servir(() => ({}), listado);
const sinRed = () =>
  servir(() => {
    throw new Error("sin red");
  });

/** `/organizations` que no contesta hasta que se libere. */
function listadoEnVuelo() {
  let liberar = () => {};
  servirListado(new Promise((resolve) => (liberar = () => resolve(ORGANIZACIONES))));
  return () => liberar();
}

describe("organizacionPorDefecto", () => {
  it.each([
    ["prefiere la de equipo aunque la personal venga primero", [org(9, true), org(21)], 21],
    ["con varios equipos toma el primero en el orden del servidor", [org(9, true), org(30), org(21)], 30],
    ["sin equipo cae en la personal", [org(9, true)], 9],
    ["sin organizaciones no inventa ninguna", [], null],
  ])("%s", (_caso, organizaciones, esperada) => {
    expect(organizacionPorDefecto(organizaciones)).toBe(esperada);
  });
});

describe("useActiveOrganizationId", () => {
  it("con el listado en vuelo no dice que no haya ninguna; al llegar arranca en el equipo y lo recuerda", async () => {
    servirListado(ORGANIZACIONES);
    const { result } = montar(() => useActiveOrganizationId());

    expect(result.current).toBeUndefined();
    expect(organizacionResuelta(result.current)).toBe(false);

    await waitFor(() => expect(result.current).toBe(21));
    expect(organizacionResuelta(result.current)).toBe(true);
    await waitFor(() => expect(recordada()).toBe(21));
  });

  it("una elección que ya no es de la persona no se respeta: daría 403 en cada pantalla", async () => {
    elegirOrganizacion(40);
    servirListado(ORGANIZACIONES);

    const { result } = montar(() => useActiveOrganizationId());

    await waitFor(() => expect(result.current).toBe(21));
  });

  // `null` sí es una respuesta: el backend resuelve la personal y las consultas
  // con ámbito tienen que salir igualmente.
  it.each([
    ["sin ninguna organización", () => servirListado([])],
    ["si la respuesta no es una lista", () => servirListado({})],
    ["si el listado falla", sinRed],
  ])("%s deja de esperar y resuelve a null", async (_caso, servirlo) => {
    servirlo();

    const { result } = montar(() => useActiveOrganizationId());

    await waitFor(() => expect(organizacionResuelta(result.current)).toBe(true));
    expect(result.current).toBeNull();
  });
});

describe("useActiveOrganizationId con la organización por defecto recordada", () => {
  it("la entrega desde el primer render y, si ya no vale, el listado la corrige", async () => {
    elegirOrganizacion(null, 40);
    const liberar = listadoEnVuelo();

    const { result } = montar(() => useActiveOrganizationId());
    expect(result.current).toBe(40);
    expect(organizacionResuelta(result.current)).toBe(true);

    liberar();
    await waitFor(() => expect(result.current).toBe(21));
    await waitFor(() => expect(recordada()).toBe(21));
  });

  it("también recuerda que no hay ninguna: `null` sale sin esperar la próxima vez", async () => {
    servirListado([]);
    const primera = montar(() => useActiveOrganizationId());
    await waitFor(() => expect(recordada()).toBeNull());
    primera.unmount();

    listadoEnVuelo();
    const segunda = montar(() => useActiveOrganizationId());
    expect(segunda.result.current).toBeNull();
  });

  it("una elección guardada manda sobre la recordada y sobre la de por defecto", async () => {
    elegirOrganizacion(9, 30);
    const liberar = listadoEnVuelo();

    const { result } = montar(() => useActiveOrganizationId());
    expect(result.current).toBe(9);

    liberar();
    await waitFor(() => expect(recordada()).toBe(21));
    expect(result.current).toBe(9);
  });

  it("si el listado falla, sigue con la recordada en vez de saltar a la personal", async () => {
    elegirOrganizacion(null, 21);
    sinRed();

    const { result } = montar(() => ({ activa: useActiveOrganizationId(), listado: useOrganizations() }));

    await waitFor(() => expect(result.current.listado.isError).toBe(true));
    expect(result.current.activa).toBe(21);
    expect(recordada()).toBe(21);
  });

  it("el HTML del servidor y la hidratación no la ven: no hay desajuste", async () => {
    elegirOrganizacion(null, 21);
    listadoEnVuelo();
    const Organizacion = () => <span>{String(useActiveOrganizationId() ?? "pendiente")}</span>;
    const pagina = () => conProveedores()({ children: <Organizacion /> });

    const contenedor = document.createElement("div");
    contenedor.innerHTML = renderToString(pagina());
    expect(contenedor.textContent).toBe("pendiente");

    const onRecoverableError = vi.fn();
    const raiz = await act(async () => hydrateRoot(contenedor, pagina(), { onRecoverableError }));

    expect(onRecoverableError).not.toHaveBeenCalled();
    expect(contenedor.textContent).toBe("21");
    await act(async () => raiz.unmount());
  });
});

describe("olvidarOrganizacionPorDefecto", () => {
  it("olvida la por defecto recordada, que puede ser de otra persona, y conserva la elegida", () => {
    elegirOrganizacion(9, 21);

    olvidarOrganizacionPorDefecto();

    expect(recordada()).toBeUndefined();
    expect(useOrganizationStore.getState().activeOrganizationId).toBe(9);
  });
});

describe("useRolActivo y usePuedeEscribir", () => {
  it.each([
    ["viewer", false],
    ["member", true],
    ["owner", true],
  ] as const)("con rol %s, ¿puede escribir? %s", async (role, puede) => {
    servirListado([org(9, true), { ...org(21), role }]);

    const { result } = montar(() => ({ rol: useRolActivo(), puede: usePuedeEscribir() }));

    // Mientras no se sabe el rol no se ofrece ningún botón de escritura.
    expect(result.current).toEqual({ rol: undefined, puede: false });
    await waitFor(() => expect(result.current).toEqual({ rol: role, puede }));
  });
});

describe("useOrganizationMembers", () => {
  it.each([
    ["por defecto deja el toast global: un selector no tiene otra forma de avisar", undefined, undefined],
    ["con errorEnLinea se silencia, porque el panel ya pinta el fallo", { errorEnLinea: true }, { silent: true }],
  ])("%s", (_caso, opciones, meta) => {
    servir(() => []);
    const { client } = montar(() => useOrganizationMembers(5, opciones));
    expect(client.getQueryCache().getAll()[0].meta).toEqual(meta);
  });
});
