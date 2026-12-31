import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { conProveedores } from "@/test/proveedores";
import { apiDoble, callMethod } from "@/test/respuesta-api";

const { toast } = vi.hoisted(() => ({ toast: { success: vi.fn(), error: vi.fn(), dismiss: vi.fn() } }));
vi.mock("@/lib/toast", () => ({ toast }));
vi.mock("@/lib/analytics", () => ({ registrarEvento: vi.fn(), primeraVez: () => true }));

const organizacion: { actual: number | null | undefined } = { actual: 5 };
vi.mock("@/hooks/use-organization", () => ({
  useActiveOrganizationId: () => organizacion.actual,
  organizacionResuelta: (id: unknown) => id !== undefined,
}));

import { perfilEnServidor } from "../../__tests__/perfil-en-servidor";
import { hydrateWeights } from "../../_lib/pesos";
import { cuerpoDePerfil, PERFIL_VACIO, usePerfilScoring } from "../use-perfil-scoring";

const RUTA = "/api/v1/me/profile";
const PERFIL: Schemas["UserProfileOut"] = {
  weights: { importe: 30, plazo: 10, competencia: 20, margen: 20, afinidad: 10, senal_tecnica: 10 },
  afinidad_keywords: ["sap"],
  excluidas: ["licencias"],
  cpvs: ["72000000"],
  ccaa: ["Galicia"],
  importe_min: 50000,
  importe_max: null,
  inherited: false,
  organization_id: 5,
  visibility: "organization",
  updated_at: "2026-09-06T16:57:21+00:00",
};
let api: ReturnType<typeof apiDoble>;

function montar(perfil: object = PERFIL) {
  api = apiDoble(perfilEnServidor(perfil));
  return renderHook(() => usePerfilScoring(), { wrapper: conProveedores() });
}
async function montarCargado() {
  const vista = montar();
  await waitFor(() => expect(vista.result.current.valores.afinidad_keywords).toEqual(["sap"]));
  return vista;
}
const guardados = () => api.llamadas(`PUT ${RUTA}`).map(({ cuerpo }) => cuerpo);

beforeEach(() => {
  organizacion.actual = 5;
});

describe("cuerpoDePerfil", () => {
  it("una lista vacía viaja como null: sin preferencia", () => {
    expect(cuerpoDePerfil(PERFIL_VACIO, 5)).toEqual({
      weights: null,
      afinidad_keywords: null,
      excluidas: null,
      cpvs: null,
      ccaa: null,
      importe_min: null,
      importe_max: null,
      organization_id: 5,
      visibility: "private",
    });
  });

  const propios = { importe: 30, plazo: 5, competencia: 20, margen: 20, afinidad: 15, senal_tecnica: 10 };
  const globales = hydrateWeights(null);
  // Apagar la penalización sí es una elección propia, aunque el 100 no cambie.
  const sinPenalizar = { ...globales, organo_anula_frecuente: 0 };
  it.each([
    ["si suman 100, viajan", propios, propios],
    ["si no suman 100, no", { ...propios, importe: 21 }, null],
    ["los globales no se guardan como propios: el perfil sigue a los que haya", globales, null],
    ["los globales sin la penalización, sí", sinPenalizar, sinPenalizar],
  ])("pesos: %s", (_caso, weights, enviados) => {
    expect(cuerpoDePerfil({ ...PERFIL_VACIO, weights }, null).weights).toEqual(enviados);
  });
});

describe("usePerfilScoring", () => {
  it("carga el perfil de la organización activa y rellena el formulario sin marcarlo sucio", async () => {
    const { result } = await montarCargado();
    expect(api.llamadas(`GET ${RUTA}`)[0].url).toBe(`${RUTA}?organization_id=5`);
    expect(result.current).toMatchObject({ hasProfile: true, dirty: false, motivoBloqueo: null });
    expect(result.current.valores).toMatchObject({
      excluidas: ["licencias"],
      ccaa: ["Galicia"],
      importe_min: 50000,
      importe_max: null,
      visibility: "organization",
    });
  });

  it("no pide el perfil mientras no se sabe la organización", () => {
    organizacion.actual = undefined;
    const { result } = montar();
    expect(api.llamadas(`GET ${RUTA}`)).toHaveLength(0);
    expect(result.current.isLoading).toBe(true);
  });

  it("un perfil guardado con todo a null existe; uno que no está guardado, no", async () => {
    const vacio = { inherited: false, visibility: "private" } as const;
    const guardado = montar({ ...vacio, updated_at: PERFIL.updated_at });
    await waitFor(() => expect(guardado.result.current.hasProfile).toBe(true));

    const sinGuardar = montar(vacio);
    await waitFor(() => expect(sinGuardar.result.current.data).toBeDefined());
    expect(sinGuardar.result.current.hasProfile).toBe(false);
  });

  it("una palabra no puede estar en lo que haces y en lo que no quieres ver", async () => {
    const { result } = await montarCargado();

    act(() => result.current.anadirIntereses({ palabras: ["Licencias", "abap"], cpvs: ["72000000", "48000000"] }));
    expect(result.current.valores).toMatchObject({
      afinidad_keywords: ["sap", "Licencias", "abap"],
      excluidas: [],
      cpvs: ["72000000", "48000000"],
    });
    expect(result.current.dirty).toBe(true);

    act(() => result.current.excluir(["SAP"]));
    expect(result.current.valores).toMatchObject({ afinidad_keywords: ["Licencias", "abap"], excluidas: ["SAP"] });

    act(() => result.current.volverAVer("SAP"));
    expect(result.current.valores.excluidas).toEqual([]);
  });

  it("alternar una comunidad la añade o la quita", async () => {
    const { result } = await montarCargado();
    act(() => result.current.alternarCcaa("Asturias"));
    expect(result.current.valores.ccaa).toEqual(["Galicia", "Asturias"]);
    act(() => result.current.alternarCcaa("Galicia"));
    expect(result.current.valores.ccaa).toEqual(["Asturias"]);
  });

  it("guardar manda el formulario entero, y «Deshacer» vuelve a lo que había", async () => {
    const { result } = await montarCargado();

    act(() => result.current.quitarPalabra("sap"));
    act(() => result.current.guardar());
    await waitFor(() => expect(guardados()).toHaveLength(1));
    expect(guardados()[0]).toMatchObject({
      afinidad_keywords: null,
      excluidas: ["licencias"],
      cpvs: ["72000000"],
      ccaa: ["Galicia"],
      organization_id: 5,
    });

    await waitFor(() => expect(result.current.saveMut.isSuccess).toBe(true));
    const [, { action }] = toast.success.mock.calls[0];
    act(() => action.onClick());
    await waitFor(() => expect(guardados()).toHaveLength(2));
    expect(guardados()[1]).toMatchObject({ afinidad_keywords: ["sap"] });
    await waitFor(() => expect(result.current.saveMut.isSuccess).toBe(true));
    expect(result.current).toMatchObject({ dirty: false, valores: { afinidad_keywords: ["sap"] } });
  });

  it("lo guardado se queda en pantalla, y ya no hay nada que guardar", async () => {
    const { result } = await montarCargado();
    act(() => result.current.anadirIntereses({ palabras: ["abap"] }));
    act(() => result.current.cambiar({ importe_max: 5e6 }));
    act(() => result.current.guardar());

    await waitFor(() => expect(result.current.saveMut.isSuccess).toBe(true));
    expect(result.current.data?.afinidad_keywords).toEqual(["sap", "abap"]);
    expect(result.current).toMatchObject({
      dirty: false,
      hasProfile: true,
      valores: { afinidad_keywords: ["sap", "abap"], excluidas: ["licencias"], importe_max: 5e6 },
    });
  });

  it("lo que se cambia mientras se guarda sigue ahí, y sin guardar", async () => {
    const { result } = await montarCargado();
    act(() => result.current.guardarCon({ afinidad_keywords: ["sap", "abap"] }));
    // Antes de que conteste el servidor.
    act(() => result.current.quitarPalabra("sap"));
    act(() => result.current.alternarCcaa("Asturias"));

    await waitFor(() => expect(result.current.saveMut.isSuccess).toBe(true));
    expect(result.current).toMatchObject({
      dirty: true,
      valores: { afinidad_keywords: ["abap"], ccaa: ["Galicia", "Asturias"] },
    });
    act(() => result.current.descartar());
    expect(result.current).toMatchObject({
      dirty: false,
      valores: { afinidad_keywords: ["sap", "abap"], ccaa: ["Galicia"] },
    });
  });

  it("volver a cargarlo trae lo de otra pestaña sin llevarse lo que se está cambiando", async () => {
    const { result } = await montarCargado();
    act(() => result.current.quitarPalabra("sap"));
    api.respuestas[`GET ${RUTA}`] = [200, { ...PERFIL, afinidad_keywords: ["abap"], cpvs: ["48000000"] }];
    act(() => result.current.reintentarCarga());

    await waitFor(() => expect(result.current.valores.cpvs).toEqual(["48000000"]));
    expect(result.current).toMatchObject({ dirty: true, valores: { afinidad_keywords: [] } });
  });

  it("«Deshacer» no se lleva lo que se ha cambiado después de guardar", async () => {
    const { result } = await montarCargado();
    act(() => result.current.guardarCon({ afinidad_keywords: [] }));
    await waitFor(() => expect(result.current.saveMut.isSuccess).toBe(true));
    act(() => result.current.alternarCcaa("Asturias"));
    act(() => toast.success.mock.calls[0][1].action.onClick());

    await waitFor(() => expect(result.current.valores.afinidad_keywords).toEqual(["sap"]));
    expect(guardados()[1]).toMatchObject({ afinidad_keywords: ["sap"], ccaa: ["Galicia"] });
    expect(result.current).toMatchObject({ dirty: true, valores: { ccaa: ["Galicia", "Asturias"] } });
  });

  describe("al cambiar de organización", () => {
    /** Retiene las peticiones con ese método hasta que se llama a lo que devuelve. */
    function retener(metodo: string) {
      const responder = globalThis.fetch;
      let contestar = () => {};
      const espera = new Promise<void>((resolve) => {
        contestar = resolve;
      });
      vi.stubGlobal("fetch", async (...call: Parameters<typeof fetch>) => {
        if (callMethod(call) === metodo) await espera;
        return responder(...call);
      });
      return contestar;
    }
    function irALaOtra(rerender: () => void) {
      api.respuestas[`GET ${RUTA}`] = [200, { ...PERFIL, afinidad_keywords: ["oracle"], organization_id: 6 }];
      organizacion.actual = 6;
      rerender();
    }
    type Vista = Awaited<ReturnType<typeof montarCargado>>;
    const seVeElDeLaOtra = ({ result }: Vista) =>
      waitFor(() => expect(result.current).toMatchObject({ dirty: false, valores: { afinidad_keywords: ["oracle"] } }));

    it("se ve su perfil y no lo que se estaba cambiando, que ya no se puede guardar", async () => {
      const vista = await montarCargado();
      act(() => vista.result.current.anadirIntereses({ palabras: ["abap"] }));
      irALaOtra(vista.rerender);

      expect(vista.result.current).toMatchObject({ data: undefined, dirty: false });
      await seVeElDeLaOtra(vista);
    });

    it("lo que se estaba guardando no toca el perfil de la otra", async () => {
      const vista = await montarCargado();
      const contestar = retener("PUT");
      act(() => vista.result.current.guardarCon({ afinidad_keywords: ["sap", "abap"] }));
      irALaOtra(vista.rerender);
      await seVeElDeLaOtra(vista);

      contestar();
      await waitFor(() => expect(vista.result.current.saveMut.isSuccess).toBe(true));
      expect(guardados()).toMatchObject([{ afinidad_keywords: ["sap", "abap"], organization_id: 5 }]);
      await seVeElDeLaOtra(vista);

      // Deshacer y volver a deshacer: el perfil de la 5 ya no se pide, y lo de la caché es viejo.
      for (const [vez, palabras] of [["sap"], ["sap", "abap"]].entries()) {
        await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(vez + 1));
        act(() => toast.success.mock.calls[vez][1].action.onClick());
        await waitFor(() => expect(guardados()).toHaveLength(vez + 2));
        expect(guardados()[vez + 1]).toMatchObject({ afinidad_keywords: palabras, organization_id: 5 });
      }
    });

    it("al volver antes de que termine de guardar se ve lo guardado, y no queda nada pendiente", async () => {
      const vista = await montarCargado();
      const contestar = retener("PUT");
      act(() => vista.result.current.guardarCon({ afinidad_keywords: ["sap", "abap"] }));
      irALaOtra(vista.rerender);
      await seVeElDeLaOtra(vista);
      organizacion.actual = 5;
      vista.rerender();
      await waitFor(() => expect(vista.result.current.valores.afinidad_keywords).toEqual(["sap"]));

      api.respuestas[`GET ${RUTA}`] = [200, { ...PERFIL, afinidad_keywords: ["sap", "abap"] }];
      contestar();
      await waitFor(() => expect(vista.result.current.saveMut.isSuccess).toBe(true));
      expect(vista.result.current).toMatchObject({ dirty: false, valores: { afinidad_keywords: ["sap", "abap"] } });
    });

    it("«Deshacer» deshace en la organización donde se guardó", async () => {
      const vista = await montarCargado();
      act(() => vista.result.current.guardarCon({ afinidad_keywords: [] }));
      await waitFor(() => expect(vista.result.current.saveMut.isSuccess).toBe(true));
      irALaOtra(vista.rerender);
      await seVeElDeLaOtra(vista);

      act(() => toast.success.mock.calls[0][1].action.onClick());
      await waitFor(() => expect(guardados()).toHaveLength(2));
      expect(guardados()[1]).toMatchObject({ afinidad_keywords: ["sap"], organization_id: 5 });
      await waitFor(() => expect(vista.result.current.saveMut.isSuccess).toBe(true));
      await seVeElDeLaOtra(vista);
    });

    it("lo que se estaba borrando no vacía el perfil de la otra", async () => {
      const vista = await montarCargado();
      api.respuestas[`DELETE ${RUTA}`] = [204];
      const contestar = retener("DELETE");
      act(() => vista.result.current.eliminar());
      irALaOtra(vista.rerender);
      await seVeElDeLaOtra(vista);

      contestar();
      await waitFor(() => expect(vista.result.current.deleteMut.isSuccess).toBe(true));
      expect(api.llamadas(`DELETE ${RUTA}`)[0].url).toBe(`${RUTA}?organization_id=5`);
      await seVeElDeLaOtra(vista);
    });
  });

  it("guardar la primera vez no ofrece deshacer: no había nada", async () => {
    const { result } = montar({ inherited: false, visibility: "private" });
    await waitFor(() => expect(result.current.data).toBeDefined());
    act(() => result.current.guardarCon({ afinidad_keywords: ["sap"], importe_max: 5e6 }));
    await waitFor(() => expect(toast.success).toHaveBeenCalled());
    expect(guardados()[0]).toMatchObject({ afinidad_keywords: ["sap"], importe_max: 5e6, weights: null });
    expect(toast.success.mock.calls[0][1].action).toBeUndefined();
  });

  it("un guardado retira el «Deshacer» del anterior, que se llevaría los dos", async () => {
    const { result } = await montarCargado();
    act(() => result.current.guardarCon({ importe_max: 5e6 }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(1));
    const { id: primero } = toast.success.mock.calls[0][1];
    expect(primero).toBeDefined();
    // Antes de mandarlo: mientras el servidor contesta también se podría pulsar.
    let enviados = 0;
    toast.dismiss.mockImplementationOnce(() => {
      enviados = guardados().length;
    });
    act(() => result.current.guardarCon({ importe_max: 6e6 }));
    await waitFor(() => expect(toast.success).toHaveBeenCalledTimes(2));
    expect(toast.dismiss).toHaveBeenLastCalledWith(primero);
    expect(enviados).toBe(1);

    // Con otro id: Sonner se lleva el aviso que llega con el de uno que se está yendo.
    expect(toast.success.mock.calls[1][1].id).not.toBe(primero);
  });
});
