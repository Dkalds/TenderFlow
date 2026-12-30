import { CONTENIDO } from "../_content/landing";
import { ANCHO, H2_LANDING } from "./landing-piel";

/**
 * Preguntas frecuentes.
 *
 * Se pinta del **mismo** array (`CONTENIDO.faq`) del que `page.tsx` construye
 * el `FAQPage` del JSON-LD. Marcar como FAQ preguntas que no están visibles en
 * la página es una infracción explícita de las directrices de Google, y la
 * forma más fácil de cometerla es mantener dos listas: si algún día este bloque
 * filtra o recorta el array, el JSON-LD de la página tiene que filtrar igual.
 */
export function FaqLanding() {
  return (
    <section className="border-divider border-t">
      <div className={`${ANCHO} py-20 md:py-24`}>
        <h2 id="faq-titulo" className={H2_LANDING}>
          {CONTENIDO.faqTitulo}
        </h2>
        <dl aria-labelledby="faq-titulo" className="divide-divider border-divider mt-10 divide-y border-y">
          {CONTENIDO.faq.map((item) => (
            <div key={item.pregunta} className="grid gap-x-14 gap-y-2 py-6 md:grid-cols-[minmax(0,5fr)_minmax(0,8fr)]">
              <dt className="text-lg leading-snug font-semibold text-balance">{item.pregunta}</dt>
              <dd className="text-muted-foreground max-w-[66ch] text-base leading-relaxed text-pretty">
                {item.respuesta}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
