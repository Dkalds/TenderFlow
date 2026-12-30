import { describe, it, expect, beforeEach, vi } from "vitest";
import { getJSON, setJSON, remove } from "@/lib/storage";

const NS = "lsap:v1:";

beforeEach(() => {
  localStorage.clear();
});

describe("getJSON", () => {
  it("lee el valor de su clave con prefijo", () => {
    localStorage.setItem(`${NS}k`, JSON.stringify({ x: 1 }));
    expect(getJSON<unknown>("k", null)).toEqual({ x: 1 });
  });

  it("devuelve la reserva, la misma, si no hay clave con prefijo", () => {
    const reserva = { count: 0 };
    localStorage.setItem("k", JSON.stringify("de otra aplicación"));
    expect(getJSON("k", reserva)).toBe(reserva);
  });

  it("devuelve la reserva si lo guardado no es JSON", () => {
    localStorage.setItem(`${NS}k`, "not-valid-json{{{");
    expect(getJSON("k", "default")).toBe("default");
  });
});

describe("setJSON", () => {
  it("guarda sólo bajo la clave con prefijo", () => {
    expect(setJSON("k", { theme: "dark" })).toBe(true);
    expect(localStorage.getItem(`${NS}k`)).toBe('{"theme":"dark"}');
    expect(localStorage.getItem("k")).toBeNull();
  });

  it("devuelve false si el almacenamiento lanza (cuota agotada)", () => {
    vi.stubGlobal("localStorage", {
      setItem: () => {
        throw new DOMException("QuotaExceededError");
      },
    });
    expect(setJSON("big", "data")).toBe(false);
  });
});

describe("remove", () => {
  it("borra sólo la clave con prefijo pedida", () => {
    for (const clave of [`${NS}k`, `${NS}otra`, "k"]) localStorage.setItem(clave, '"valor"');
    remove("k");
    expect(localStorage.getItem(`${NS}k`)).toBeNull();
    expect(localStorage.getItem(`${NS}otra`)).toBe('"valor"');
    expect(localStorage.getItem("k")).toBe('"valor"');
  });
});

it("en el servidor, sin `window`, no hace nada ni lanza", () => {
  localStorage.setItem(`${NS}k`, '"valor"');
  vi.stubGlobal("window", undefined);
  expect(getJSON("k", "ssr-fallback")).toBe("ssr-fallback");
  expect(setJSON("k", "otro")).toBe(false);
  expect(() => remove("k")).not.toThrow();
});
