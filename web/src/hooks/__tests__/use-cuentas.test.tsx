/**
 * `use-cuentas`: seguir un órgano, el único seguimiento con efectos.
 *
 * El ámbito es la organización activa: sin `organization_id` el backend
 * resuelve la personal, y una cuenta creada ahí solo avisa a quien la creó. El
 * nombre del órgano viaja con la grafía del expediente; plegarlo es del servidor.
 */
import { act, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  type Cuenta,
  useBuscarOrganos,
  useCrearCuenta,
  useCuentaDeOrgano,
  useCuentas,
  useCuentasResumen,
  useDejarDeSeguirCuenta,
  useDejarDeSeguirOrgano,
  useFichaCuenta,
  useRecuperarCuenta,
  useSeguirCuenta,
} from "@/hooks/use-cuentas";
import { registrarEvento } from "@/lib/analytics";
import { cuentaKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  cuerpos,
  elegirOrganizacion,
  lanzar,
  limpiar,
  montar,
  org,
  partida,
  pedidas,
  servir,
  SIN_RESPUESTA,
} from "./entorno";
import { jsonResponse } from "./fetch-call";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn() }));

const ORGANO = "AYUNTAMIENTO DE ALCALÁ";
const ALCALA: Cuenta = {
  id: 7,
  organization_id: 21,
  nombre: "Ayuntamiento de Alcalá",
  organo_nombre: "Ayuntamiento de Alcalá",
  organo_norm: "ayuntamiento de alcala",
  organos: [{ id: 70, organo_nombre: "Ayuntamiento de Alcalá", organo_norm: "ayuntamiento de alcala" }],
  created_at: "2026-09-20T00:00:00Z",
};
const SIN_CUERPO = () => new Response(null, { status: 204 });

const servirEnEquipo = (responder: Parameters<typeof servir>[0]) => servir(responder, [org(3, true), org(21)]);

/** Monta el hook con la organización ya elegida, como quien pulsa con la pantalla cargada. */
function montarEnEquipo<R, P>(hook: (props: P) => R, opciones?: { initialProps: P }) {
  elegirOrganizacion(21);
  return montar(hook, opciones);
}

afterEach(limpiar);

describe("lecturas", () => {
  it("la lista es la de la organización activa, y no pregunta antes de saber cuál es", async () => {
    const fetchMock = servirEnEquipo(() => [ALCALA]);

    const { result } = montar(() => useCuentas());
    await waitFor(() => expect(result.current.data).toEqual([ALCALA]));

    expect(pedidas(fetchMock, "/cuentas")).toEqual(["GET /api/v1/cuentas?organization_id=21"]);
  });

  it("«¿es cuenta este órgano?» lo contesta el servidor; sin órgano no se pregunta y sin cuenta es null", async () => {
    const fetchMock = servirEnEquipo((url) => (partida(url)[1].organo === ORGANO ? [ALCALA] : []));
    const { result, rerender } = montarEnEquipo(useCuentaDeOrgano, { initialProps: null as string | null });
    expect(result.current.fetchStatus).toBe("idle");

    rerender(ORGANO);
    await waitFor(() => expect(result.current.data).toEqual(ALCALA));
    rerender("Ayuntamiento de Soria");
    await waitFor(() => expect(result.current.data).toBeNull());

    expect(pedidas(fetchMock, "/cuentas").map(partida)).toEqual([
      ["GET /api/v1/cuentas", { organization_id: "21", organo: ORGANO }],
      ["GET /api/v1/cuentas", { organization_id: "21", organo: "Ayuntamiento de Soria" }],
    ]);
  });

  it("el resumen y la ficha preguntan en la organización activa", async () => {
    const fetchMock = servirEnEquipo(() => ({}));

    const { result } = montar(() => [useCuentasResumen().isSuccess, useFichaCuenta(7).isSuccess]);
    await waitFor(() => expect(result.current).toEqual([true, true]));

    expect(pedidas(fetchMock, "/cuentas").sort()).toEqual([
      "GET /api/v1/cuentas/7?organization_id=21",
      "GET /api/v1/cuentas/resumen?organization_id=21",
    ]);
  });

  it("la ficha sin id válido no pregunta", () => {
    servirEnEquipo(() => ({}));
    expect(montarEnEquipo(() => useFichaCuenta(null)).result.current.fetchStatus).toBe("idle");
  });

  it("el buscador no pregunta con menos de tres letras y luego sí, con el término", async () => {
    const candidato = { organo_nombre: "Pleno del Ayuntamiento de Soria", expedientes: 12, cuenta_id: null };
    const fetchMock = servirEnEquipo(() => [candidato]);

    const { result, rerender } = montarEnEquipo((termino: string) => useBuscarOrganos(termino), {
      initialProps: "so",
    });
    expect(result.current).toMatchObject({ activa: false, candidatos: [], isFetching: false });

    rerender("soria");
    await waitFor(() => expect(result.current.candidatos).toEqual([candidato]));
    expect(pedidas(fetchMock, "buscar-organos").map(partida)).toEqual([
      ["GET /api/v1/cuentas/buscar-organos", { q: "soria", organization_id: "21" }],
    ]);
  });
});

describe("seguir y dejar de seguir", () => {
  it("seguir manda el órgano, deja la cuenta real y mide tras el 201", async () => {
    const fetchMock = servirEnEquipo(() => jsonResponse(ALCALA, 201));
    const { client, result } = montarEnEquipo(() => useSeguirCuenta());

    await act(() => result.current.mutateAsync(ORGANO));

    expect(pedidas(fetchMock, "POST")).toEqual(["POST /api/v1/cuentas?organization_id=21"]);
    expect(cuerpos(fetchMock, "POST")).toEqual([{ organo: ORGANO }]);
    expect(vi.mocked(registrarEvento).mock.calls).toEqual([["organo_seguido", { accion: "seguir" }]]);
    expect(toast.success).toHaveBeenCalledWith(
      "Órgano añadido a la cuenta «Ayuntamiento de Alcalá» de tu organización",
    );
    // Con el id negativo de la fila optimista, dejar de seguir justo después
    // intentaría borrar una cuenta que no existe.
    expect(client.getQueryData(cuentaKeys.deOrgano(21, ORGANO))).toEqual(ALCALA);
  });

  it("marca en el acto, antes de que conteste el servidor, y todavía no mide", async () => {
    servirEnEquipo(() => SIN_RESPUESTA);
    const { client, result } = montarEnEquipo(() => useSeguirCuenta());
    const clave = cuentaKeys.deOrgano(21, ORGANO);
    client.setQueryData(clave, null);

    act(() => result.current.mutate(ORGANO));

    await waitFor(() => expect(client.getQueryData(clave)).toMatchObject({ organo_nombre: ORGANO }));
    expect(registrarEvento).not.toHaveBeenCalled();
  });

  it.each([
    [
      "una cuenta borra por id y la quita de la lista",
      () => lanzar(useDejarDeSeguirCuenta(), { id: 7 }),
      { clave: cuentaKeys.lista(21), antes: [ALCALA], despues: [] as Cuenta[] | null },
      ["DELETE /api/v1/cuentas/7", { organization_id: "21" }],
    ],
    [
      "un órgano borra por nombre y desmarca el botón",
      () => lanzar(useDejarDeSeguirOrgano(), ORGANO),
      { clave: cuentaKeys.deOrgano(21, ORGANO), antes: ALCALA, despues: null },
      ["DELETE /api/v1/cuentas/por-organo", { organo: ORGANO, organization_id: "21" }],
    ],
  ])("dejar de seguir %s, y mide la baja", async (_que, hook, { clave, antes, despues }, peticion) => {
    const fetchMock = servirEnEquipo(SIN_CUERPO);
    const { client, result } = montarEnEquipo(hook);
    client.setQueryData<unknown>(clave, antes);

    await act(result.current);

    expect(pedidas(fetchMock, "DELETE").map(partida)).toEqual([peticion]);
    expect(client.getQueryData(clave)).toEqual(despues);
    expect(vi.mocked(registrarEvento).mock.calls).toEqual([["organo_seguido", { accion: "dejar_de_seguir" }]]);
  });

  it.each([
    ["seguir un órgano", () => lanzar(useSeguirCuenta(), ORGANO), cuentaKeys.deOrgano(21, ORGANO), null],
    ["dejar de seguir una cuenta", () => lanzar(useDejarDeSeguirCuenta(), { id: 7 }), cuentaKeys.lista(21), [ALCALA]],
    [
      "dejar de seguir un órgano",
      () => lanzar(useDejarDeSeguirOrgano(), ORGANO),
      cuentaKeys.deOrgano(21, ORGANO),
      ALCALA,
    ],
  ])("si falla %s, deshace, enseña el motivo de la API y no mide", async (_que, hook, clave, antes) => {
    const description = "El rol viewer es de solo lectura.";
    servirEnEquipo(() => jsonResponse({ title: "Forbidden", status: 403, detail: description }, 403));
    const { client, result } = montarEnEquipo(hook);
    client.setQueryData<unknown>(clave, antes);

    await act(() => result.current().catch(() => undefined));

    expect(client.getQueryData(clave)).toEqual(antes);
    expect(toast.error).toHaveBeenCalledWith(expect.any(String), { description });
    expect(registrarEvento).not.toHaveBeenCalled();
  });
});

describe("useCrearCuenta y useRecuperarCuenta", () => {
  it("crea con varios órganos, sin mandar nombre ni nota vacíos, y mide el alta", async () => {
    const fetchMock = servirEnEquipo(() => jsonResponse(ALCALA, 201));
    const { result } = montarEnEquipo(() => useCrearCuenta());
    const organos = ["Pleno", "Junta de Gobierno"];

    await act(() => result.current.mutateAsync({ nombre: "   ", organos, nota: "" }));

    expect(pedidas(fetchMock, "POST")).toEqual(["POST /api/v1/cuentas?organization_id=21"]);
    // Sin nombre, el servidor pone el del primer órgano.
    expect(cuerpos(fetchMock, "POST")).toEqual([{ organos }]);
    expect(registrarEvento).toHaveBeenCalledWith("organo_seguido", { accion: "seguir" });
  });

  it("deshacer rehace la cuenta y le vuelve a poner sus etiquetas, con el id nuevo", async () => {
    const fetchMock = servirEnEquipo((url) => (url.includes("/etiquetas") ? {} : { ...ALCALA, id: 9 }));
    const { result } = montarEnEquipo(() => useRecuperarCuenta());
    const copia = { nombre: ALCALA.nombre, organos: [ORGANO], nota: "Renueva en Q1" };

    await act(() => result.current.mutateAsync({ ...copia, etiquetaIds: [3, 4] }));

    expect(pedidas(fetchMock, "POST").map((p) => partida(p)[0])).toEqual([
      "POST /api/v1/cuentas",
      "POST /api/v1/etiquetas/aplicar",
      "POST /api/v1/etiquetas/aplicar",
    ]);
    expect(cuerpos(fetchMock, "POST")).toEqual([
      copia,
      { etiqueta_id: 3, objeto_tipo: "cuenta", objeto_id: "9" },
      { etiqueta_id: 4, objeto_tipo: "cuenta", objeto_id: "9" },
    ]);
  });
});
