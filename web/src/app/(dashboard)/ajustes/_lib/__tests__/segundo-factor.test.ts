import { expect, it } from "vitest";
import { ApiError } from "@/lib/api-client";
import {
  agruparSecreto,
  codigoDeRecuperacionValido,
  codigoTotpValido,
  limpiarCodigo,
  mensajeDelSegundoFactor,
  secretoDeUri,
} from "../segundo-factor";

it.each([
  ["otpauth://totp/TenderFlow:ana%40example.com?secret=JBSWY3DPEHPK3PXP&issuer=TenderFlow", "JBSWY3DPEHPK3PXP"],
  ["otpauth://totp/TenderFlow:ana?issuer=TenderFlow", null],
  ["no es un uri", null],
])("la clave de %s es %s", (uri, clave) => {
  expect(secretoDeUri(uri)).toBe(clave);
});

it("parte la clave en bloques de cuatro para teclearla sin perderse", () => {
  expect(agruparSecreto("JBSWY3DPEHPK3PXP")).toBe("JBSW Y3DP EHPK 3PXP");
  expect(agruparSecreto("ABCDEF")).toBe("ABCD EF");
});

it("limpia espacios y guiones que la gente copia con el código", () => {
  expect(limpiarCodigo(" 123 456 ")).toBe("123456");
  expect(limpiarCodigo("abcd-ef01-2345-6789")).toBe("abcdef0123456789");
});

it("un TOTP son seis cifras; uno de recuperación, dieciséis caracteres hexadecimales", () => {
  expect(["123456", "12345", "12345a"].map(codigoTotpValido)).toEqual([true, false, false]);
  expect(["0123456789abcdef", "0123456789ABCDEF", "0123456789abcdeg"].map(codigoDeRecuperacionValido)).toEqual([
    true,
    true,
    false,
  ]);
});

it.each([
  ["un código rechazado se explica", 400, "Invalid TOTP code", /código no es válido/],
  ["el bloqueo por intentos dice que hay que esperar", 429, "Too many failed MFA attempts.", /Espera unos minutos/],
  ["cualquier otro fallo usa el mensaje de siempre", 500, "boom", /Error del servidor/],
])("%s, sin hablar de HTTP", (_caso, status, detalle, esperado) => {
  const mensaje = mensajeDelSegundoFactor(new ApiError(status, detalle));
  expect(mensaje).toMatch(esperado);
  expect(mensaje).not.toContain(String(status));
  expect(mensaje).not.toContain(detalle);
});
