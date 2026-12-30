import { describe, expect, it } from "vitest";
import { SITE_URL } from "../site";
import { listaJsonLd, migasJsonLd, serializarJsonLd } from "../jsonld";

it("migasJsonLd numera desde 1 y absolutiza las rutas contra SITE_URL", () => {
  const migas = [
    { nombre: "Inicio", ruta: "/" },
    { nombre: "Galicia", ruta: "/licitaciones/galicia" },
  ];
  // Google descarta el bloque entero, y en silencio, si `item` es relativo.
  expect(migasJsonLd(migas)).toEqual({
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: [
      { "@type": "ListItem", position: 1, name: "Inicio", item: `${SITE_URL}/` },
      { "@type": "ListItem", position: 2, name: "Galicia", item: `${SITE_URL}/licitaciones/galicia` },
    ],
  });
  expect(migasJsonLd([]).itemListElement).toEqual([]);
});

it("listaJsonLd declara el número de elementos y los absolutiza", () => {
  const jsonld = listaJsonLd("Licitaciones en Galicia", [
    { titulo: "Obras", ruta: "/licitaciones/galicia/obras/R1" },
    { titulo: "Servicios", ruta: "/licitaciones/galicia/servicios/R2" },
  ]);
  expect(jsonld).toMatchObject({ "@type": "ItemList", name: "Licitaciones en Galicia", numberOfItems: 2 });
  expect(jsonld.itemListElement.map((e) => e.url)).toEqual([
    `${SITE_URL}/licitaciones/galicia/obras/R1`,
    `${SITE_URL}/licitaciones/galicia/servicios/R2`,
  ]);
  expect(listaJsonLd("Vacío", [])).toMatchObject({ numberOfItems: 0, itemListElement: [] });
});

/**
 * La superficie pública se sirve con `'unsafe-inline'` (ver `src/proxy.ts`): un
 * título con `</script>` cerraría el bloque y lo que siguiera sería HTML
 * ejecutable. Este escape es la única defensa.
 */
describe("serializarJsonLd", () => {
  it.each([
    ["una etiqueta de cierre de script", "Suministro </script><script>alert(1)</script>", /</],
    ["un `<` cualquiera", "importe < 50.000 EUR", /</],
    // Legales en JSON, pero salto de línea para el parser de JavaScript.
    ["los separadores de línea U+2028 y U+2029", "antes\u2028despues\u2029fin", /[\u2028\u2029]/],
  ])("escapa %s, y el consumidor lee el texto original", (_caso, titulo, prohibido) => {
    const salida = serializarJsonLd({ titulo });
    expect(salida).not.toMatch(prohibido);
    expect(JSON.parse(salida)).toEqual({ titulo });
  });
});
