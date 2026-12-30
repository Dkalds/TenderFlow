import Link from "next/link";
import { obtenerHubs, obtenerResumenPublico } from "@/lib/publico-api";
import { formatDate, formatNumber, ZONA_ES } from "@/lib/utils";
import { CONTENIDO } from "../_content/landing";

/**
 * Las cifras reales del corpus y su fecha, bajo el hero: mandan los concursos que
 * admiten ofertas, y las dos últimas son la entrada a su índice.
 *
 * La landing no citaba ni un dato pese a tener tres agregados públicos a una
 * llamada de distancia. Una página cuyo producto vende confianza en el dato no
 * enseñaba ninguno, y el visitante tenía que creerse el tamaño del corpus.
 *
 * Cumple ADR-014 por construcción: los números salen tal cual del backend
 * —`/publico/sitemap/resumen` da el total y la fecha, `/publico/hubs` los
 * concursos en plazo y las dos listas ya filtradas por su umbral—, y aquí sólo se
 * cuenta la longitud de lo que el endpoint devolvió. No se agrega, no se deriva
 * y no se estima nada.
 *
 * Las etiquetas dicen exactamente lo que el número es. El total avisa de que
 * cuenta lo ya cerrado: la mayor parte son contratos adjudicados, y sin esa
 * coletilla se leía como el tamaño del mercado abierto. «Con índice propio» y
 * «con volumen» por lo mismo — el backend sólo devuelve las comunidades y los
 * CPV que superan su mínimo de expedientes.
 *
 * La fecha responde a lo único que las cifras no acreditan: **la frescura**. El
 * hero promete fuentes a diario y esto es lo que lo respalda en pantalla. Va
 * como fecha absoluta y no como «hace
 * N horas» porque la página es ISR con una hora de revalidación: un relativo
 * calculado al generar puede llevar hasta una hora de retraso y se leería como
 * un dato en vivo que no es. La fecha absoluta no envejece mal, y `ZONA_ES` la
 * fija en la zona del corpus en vez de en el UTC del runtime.
 *
 * Sin animación de entrada de los números: el presupuesto de movimiento del
 * proyecto prohíbe animar el dato que el usuario vino a leer.
 */
export async function FranjaDatos() {
  const [resumen, hubs] = await Promise.all([obtenerResumenPublico(), obtenerHubs()]);

  // Qué queda en este camino, ahora que `publico-api` **lanza**.
  //
  // Desde 2026-08 un fallo de transporte o un 5xx ya no llegan aquí como un
  // objeto vacío: `obtenerResumenPublico`/`obtenerHubs` tiran `ErrorApiPublica`
  // y nadie la captura aguas arriba, a propósito (ver el docstring de
  // `lib/publico-api.ts`). Envolver este `Promise.all` en un `try/catch` para
  // servir la landing sin franja sería la degradación cómoda y el bug caro:
  // Next hornearía esa versión mutilada en la caché ISR durante la hora
  // siguiente, que es exactamente lo que ese módulo existe para no hacer. Con el
  // `throw`, la regeneración falla, **se conserva la copia buena** y se vuelve a
  // intentar; la landing sólo cae de verdad si la API está caída en el primer
  // render, cuando todavía no hay copia que conservar.
  //
  // Lo que sí se decide aquí es el otro caso, el que no es un error: la API
  // respondió y no hay corpus que citar. Pasa en el build de CI (compila sin
  // `API_BASE_URL`, y `pedir` degrada a "sin dato" sólo ahí) y pasaría con un
  // corpus vacío de verdad. Antes de enseñar ceros o un esqueleto, no se enseña
  // nada; con ISR, la primera revalidación con datos rellena la franja. El aviso
  // por consola existe porque desaparecer en silencio era el problema: la única
  // prueba dura de la página se esfumaba hasta una hora sin dejar rastro.
  if (resumen.total <= 0 || hubs.ccaa.length === 0 || hubs.cpv.length === 0) {
    console.warn("[landing] franja de cifras omitida: la API pública no devolvió corpus", {
      total: resumen.total,
      ccaa: hubs.ccaa.length,
      cpv: hubs.cpv.length,
    });
    return null;
  }

  // `agruparSiempre`: las cifras se leen juntas, y sin él el recuento de
  // códigos CPV salía como "1038" al lado de "417.182" — mismo locale, dos
  // formatos, porque `es-ES` no agrupa los números de cuatro dígitos.
  const cifra = (n: number) => formatNumber(n, "es-ES", { agruparSiempre: true });
  const total = { valor: cifra(resumen.total), etiqueta: CONTENIDO.franjaExpedientes };
  // Manda lo que se puede ganar hoy; el total, con lo cerrado dentro, va en la lista.
  const [principal, ...resto] = hubs.en_plazo
    ? [{ valor: cifra(hubs.en_plazo), etiqueta: CONTENIDO.franjaEnPlazo }, total]
    : [total];
  const filas: { valor: string; etiqueta: string; href?: string }[] = [
    ...resto,
    {
      valor: cifra(hubs.ccaa.length),
      etiqueta: CONTENIDO.franjaComunidades,
      href: "/licitaciones",
    },
    { valor: cifra(hubs.cpv.length), etiqueta: CONTENIDO.franjaCpv, href: "/cpv" },
  ];

  return (
    <section aria-label="Los datos públicos en cifras" className="lg:pt-12">
      <dl>
        <div className="flex flex-col-reverse">
          <dt className="text-foreground/85 mt-3 text-base">{principal.etiqueta}</dt>
          <dd className="font-display tf-tnum text-6xl leading-none font-semibold tracking-[-0.04em] md:text-7xl">
            {principal.valor}
          </dd>
        </div>
      </dl>
      <dl className="border-divider divide-divider mt-8 divide-y border-y">
        {filas.map((fila) => (
          <div key={fila.etiqueta} className="group relative flex items-baseline justify-between gap-6 py-3">
            <dt className="text-muted-foreground text-sm">
              {fila.href ? (
                <Link
                  href={fila.href}
                  className="group-hover:text-primary focus-visible:ring-ring rounded-sm transition-colors after:absolute after:inset-0 focus-visible:ring-2 focus-visible:outline-none"
                >
                  {fila.etiqueta}
                </Link>
              ) : (
                fila.etiqueta
              )}
            </dt>
            <dd className="font-display tf-tnum text-tf-display font-semibold">{fila.valor}</dd>
          </div>
        ))}
      </dl>
      {/* Un corpus sin fecha no pinta fecha: el backend la declara opcional para que aquí no se invente. */}
      {resumen.actualizado && (
        <p className="text-muted-foreground mt-5 text-sm">
          {CONTENIDO.franjaActualizado}:{" "}
          <time dateTime={resumen.actualizado} className="text-foreground font-medium">
            {formatDate(resumen.actualizado, "es-ES", ZONA_ES)}
          </time>
        </p>
      )}
      <p className="text-muted-foreground mt-2 max-w-[62ch] text-xs leading-relaxed">{CONTENIDO.franjaNota}</p>
    </section>
  );
}
