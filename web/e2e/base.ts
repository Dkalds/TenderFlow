import { test as base, expect, type BrowserContext } from "@playwright/test";

export * from "@playwright/test";

/**
 * El `test` de todos los specs: el de Playwright, y además el test falla si el
 * navegador lanzó un error de JavaScript o el servidor respondió un 5xx.
 *
 * Una pantalla puede enseñar lo que el test busca con la hidratación rota o con
 * una petición caída al lado, y sin esto pasaba en verde. Se engancha a los
 * contextos del navegador y no a `page` para cubrir también los que un test abre
 * a mano (la segunda persona de un recorrido). Los 4xx no cuentan: varios specs
 * los provocan para comprobar qué se enseña. Tampoco lo que no pide el navegador:
 * las llamadas de `page.request` y las de Next a la API al renderizar.
 */
export const test = base.extend<{ sinErrores: void }>({
  sinErrores: [
    async ({ browser }, entregar) => {
      const errores: string[] = [];
      const vigilar = (contexto: BrowserContext) => {
        contexto.on("weberror", (fallo) => errores.push(`${fallo.page()?.url()}: ${fallo.error().message}`));
        contexto.on("response", (respuesta) => {
          if (respuesta.status() < 500) return;
          errores.push(`${respuesta.status()} ${respuesta.request().method()} ${respuesta.url()}`);
        });
      };
      browser.on("context", vigilar);
      await entregar();
      browser.off("context", vigilar);
      expect(errores, "errores de JavaScript o respuestas 5xx durante el test").toEqual([]);
    },
    { auto: true },
  ],
});
