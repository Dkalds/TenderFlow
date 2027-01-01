/** Qué se le dice al usuario cuando algo falla. Reintentos y agrupación: `query-retry.test.ts`. */
import { describe, it, expect, vi } from "vitest";
import { QueryClient } from "@tanstack/react-query";
import {
  crearMutationCache,
  descripcionDeConflicto,
  detalleTecnico,
  getErrorMessage,
  META_ERROR_EN_LINEA,
  notifyQueryError,
  notifyMutationError,
  notifyMutationSuccess,
  TIPO_CONSULTA_CANCELADA,
} from "@/lib/query-feedback";
import { ApiError } from "@/lib/api-client";
import { META_SESION_RECIENTE, TIPO_REAUTENTICACION } from "@/lib/reautenticacion";

vi.mock("@/lib/toast", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

import { toast } from "@/lib/toast";

describe("getErrorMessage", () => {
  it.each([
    [
      "una consulta cancelada por tiempo enseña el detail, que dice qué hacer",
      new ApiError(503, "La consulta tardó demasiado. Acota los filtros.", TIPO_CONSULTA_CANCELADA),
      "La consulta tardó demasiado. Acota los filtros.",
    ],
    ["un 5xx", new ApiError(500, "Internal"), "Error del servidor. Vuelve a intentarlo en unos segundos."],
    // Al leer, el mensaje es el de su estado y no el detail.
    ["un 403 al leer", new ApiError(403, "Scope insuficiente."), "No tienes permiso para ver esto."],
    ["un 404 al leer", new ApiError(404, "Not Found"), "No existe o ya no está disponible."],
    ["un 422 al leer", new ApiError(422, "Datos inválidos."), "Algún filtro no es válido; revísalo."],
    ["otro 4xx enseña el detail", new ApiError(400, "Rango invertido."), "Rango invertido."],
    ["un 4xx sin detail", new ApiError(400, ""), "No se pudo completar la solicitud."],
    ["un fallo de red en Chrome", new Error("Failed to fetch"), "Sin conexión. Vuelve a intentarlo."],
    [
      "un fallo de red en Firefox",
      new Error("NetworkError when attempting to fetch resource."),
      "Sin conexión. Vuelve a intentarlo.",
    ],
    ["un fallo de red en Safari", new Error("Load failed"), "Sin conexión. Vuelve a intentarlo."],
    ["un Error cualquiera", new Error("Something broke"), "Something broke"],
    ["una cadena", "string error", "Ocurrió un error inesperado."],
    ["null", null, "Ocurrió un error inesperado."],
    ["un número", 42, "Ocurrió un error inesperado."],
  ])("%s", (_caso, error, mensaje) => {
    expect(getErrorMessage(error)).toBe(mensaje);
  });

  it.each([
    [409, "Ya existe una regla con ese nombre."],
    [404, "Oportunidad no encontrada."],
  ])("al actuar, el detail de un %d explica qué falló de lo pedido", (status, detail) => {
    expect(getErrorMessage(new ApiError(status, detail), "accion")).toBe(detail);
  });
});

describe("detalleTecnico", () => {
  it.each([
    [
      "un ApiError da estado, método y ruta, y el detail original si no es el visible",
      new ApiError(404, "Recurso no encontrado.", undefined, "GET /api/v1/empresas/8"),
      "404 · GET /api/v1/empresas/8 — Recurso no encontrado.",
    ],
    [
      "no repite el mensaje que ya se enseña",
      new ApiError(400, "Rango invertido.", undefined, "GET /api/v1/detalle"),
      "400 · GET /api/v1/detalle",
    ],
    ["sin ruta, al menos el estado", new ApiError(500, "Internal"), "500 — Internal"],
    ["un fallo de red conserva el mensaje del navegador", new Error("Failed to fetch"), "Failed to fetch"],
    ["un Error cuyo mensaje ya es el visible no añade nada", new Error("backend caído"), undefined],
    ["sin error no hay detalle", null, undefined],
  ])("%s", (_caso, error, detalle) => {
    expect(detalleTecnico(error)).toBe(detalle);
  });

  it("si quien pinta enseña otro mensaje, el detail que no se ve va al detalle", () => {
    // Un 429 enseña por defecto su `detail`; el asistente, el mensaje del estado.
    const err = new ApiError(429, "Presupuesto LLM daily global agotado.", undefined, "POST /api/v1/ask");
    expect(detalleTecnico(err)).toBe("429 · POST /api/v1/ask");
    expect(detalleTecnico(err, "Demasiadas peticiones seguidas. Espera unos segundos.")).toBe(
      "429 · POST /api/v1/ask — Presupuesto LLM daily global agotado.",
    );
    expect(detalleTecnico(new Error("boom"), "El asistente no pudo responder.")).toBe("boom");
  });
});

describe.each([
  ["notifyQueryError", notifyQueryError, "Error al cargar datos"],
  ["notifyMutationError", notifyMutationError, "La acción no se pudo completar"],
])("%s", (_nombre, notificar, tituloPorDefecto) => {
  it.each([
    ["con `silent`", new Error("oops"), { silent: true }],
    // El error ya se pinta en el panel.
    ["con META_ERROR_EN_LINEA", new Error("oops"), META_ERROR_EN_LINEA],
    ["ante un 401: el redirect a login ya lo resuelve", new ApiError(401, "Unauthorized"), undefined],
  ])("calla %s", (_caso, error, meta) => {
    notificar(error, meta);
    expect(toast.error).not.toHaveBeenCalled();
  });

  it.each([
    ["su título por defecto", undefined, tituloPorDefecto],
    ["el `errorTitle` del meta", { errorTitle: "Otro título" }, "Otro título"],
  ])("avisa una vez con %s", (_caso, meta, titulo) => {
    notificar(new Error("x"), meta);
    expect(toast.error).toHaveBeenCalledExactlyOnceWith(titulo, expect.any(Object));
  });
});

describe("mutaciones", () => {
  it("meta.errorDescription manda sobre el detail cuando devuelve texto, y si no, el detail", () => {
    const meta = { errorTitle: "No se pudo guardar", errorDescription: descripcionDeConflicto };
    notifyMutationError(new ApiError(409, "version mismatch"), meta);
    expect(toast.error).toHaveBeenLastCalledWith("No se pudo guardar", {
      description: expect.stringContaining("Alguien del equipo la cambió"),
    });
    notifyMutationError(new ApiError(400, "Nombre duplicado"), meta);
    expect(toast.error).toHaveBeenLastCalledWith("No se pudo guardar", {
      description: "Nombre duplicado",
    });
  });

  it("con meta.enBloque, varios fallos son el mismo aviso, que dice cuántos", () => {
    const meta = { errorTitle: "No se pudo seguir", enBloque: true };
    notifyMutationError(new ApiError(400, "Ya existe"), meta);
    expect(toast.error).toHaveBeenCalledWith("No se pudo seguir", {
      description: "Ya existe",
      id: "No se pudo seguir",
    });
    notifyMutationError(new ApiError(400, "Ya existe"), meta);
    expect(toast.error).toHaveBeenLastCalledWith("No se pudo seguir", {
      description: "Ya existe (2 peticiones afectadas)",
      id: "No se pudo seguir",
    });
  });

  it("con meta.accion, el aviso lleva su botón y dura lo bastante para pulsarlo", () => {
    const accion = { label: "Reintentar", onClick: vi.fn() };
    notifyMutationError(new ApiError(400, "Nombre duplicado"), { accion });
    expect(toast.error).toHaveBeenCalledExactlyOnceWith(
      expect.any(String),
      expect.objectContaining({ action: accion, duration: 30_000 }),
    );
  });

  it("si la acción pide haber entrado hace poco, ofrece volver a entrar en vez del detail", () => {
    const error = new ApiError(403, "Reauthenticate before performing this.", TIPO_REAUTENTICACION);
    const meta = { ...META_SESION_RECIENTE, errorTitle: "No se pudo dar el acceso" };
    notifyMutationError(error, meta);
    expect(toast.error).toHaveBeenLastCalledWith("No se pudo dar el acceso", {
      description: expect.stringContaining("Vuelve a entrar"),
      action: { label: "Volver a entrar", onClick: expect.any(Function) },
      duration: 30_000,
    });

    // Otro fallo de la misma acción sigue contando lo suyo, sin ese botón.
    notifyMutationError(new ApiError(422, "Ese dominio no se puede conceder."), meta);
    expect(toast.error).toHaveBeenLastCalledWith("No se pudo dar el acceso", {
      description: "Ese dominio no se puede conceder.",
    });
  });

  it("la MutationCache avisa una sola vez, con el título del meta, aunque la mutación tenga onError", async () => {
    const qc = new QueryClient({ mutationCache: crearMutationCache() });
    const deshacer = vi.fn();
    const mutacion = qc.getMutationCache().build(qc, {
      mutationFn: () => Promise.reject(new ApiError(403, "El rol viewer es de solo lectura.")),
      meta: { errorTitle: "No se pudo crear la cuenta" },
      onError: deshacer,
    });
    await expect(mutacion.execute(undefined)).rejects.toThrow();
    expect(deshacer).toHaveBeenCalledTimes(1);
    expect(toast.error).toHaveBeenCalledExactlyOnceWith("No se pudo crear la cuenta", {
      description: "El rol viewer es de solo lectura.",
    });
  });

  it("un éxito sólo avisa si el meta trae mensaje", () => {
    notifyMutationSuccess(undefined);
    notifyMutationSuccess({});
    expect(toast.success).not.toHaveBeenCalled();
    notifyMutationSuccess({ successMessage: "Guardado!" });
    expect(toast.success).toHaveBeenCalledWith("Guardado!");
  });
});
