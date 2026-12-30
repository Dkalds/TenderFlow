import { expect, it } from "vitest";
import { filteredQueryKey, filteredQueryUrl, mergeFilteredParams } from "@/lib/filtered-query";

it("mergeFilteredParams: el ámbito gana a los parámetros explícitos, y los overrides al ámbito", () => {
  const ambito = { tecnologia: "SAP", ccaa: "MD" };
  const explicitos = { ccaa: "CT", limit: "20" };
  expect(mergeFilteredParams(ambito, explicitos)).toEqual({ tecnologia: "SAP", ccaa: "MD", limit: "20" });
  expect(mergeFilteredParams(ambito, explicitos, { tecnologia: "Oracle" })).toEqual({
    tecnologia: "Oracle",
    ccaa: "MD",
    limit: "20",
  });
});

it.each([
  ["sin parámetros queda sin `?`", "/api/v1/x", {}, "/api/v1/x"],
  [
    "fusiona sobre la query de la ruta, sin un segundo `?`",
    "/api/v1/analytics/trends?group_by=month",
    { tecnologia: "SAP" },
    "/api/v1/analytics/trends?group_by=month&tecnologia=SAP",
  ],
  ["los parámetros ganan a los literales de la ruta", "/api/v1/x?limit=5", { limit: "20" }, "/api/v1/x?limit=20"],
])("filteredQueryUrl: %s", (_caso, ruta, params, url) => {
  expect(filteredQueryUrl(ruta, params)).toBe(url);
});

it("la clave es baseKey + url + parámetros, con baseKey como prefijo invalidable", () => {
  const key = filteredQueryKey(["analytics", "overview"], "/api/v1/analytics/overview", { q: "erp" });
  expect(key).toEqual(["analytics", "overview", "/api/v1/analytics/overview", { q: "erp" }]);
});
