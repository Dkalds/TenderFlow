import type { Metadata } from "next";
import { EnlaceIrPublico } from "./_components/enlace-ir";
import { TITULO_PAGINA } from "./_components/piel-publica";

/**
 * 404 de la superficie pública.
 *
 * Sin este fichero, un `notFound()` de un hub o de una ficha subía hasta
 * `app/not-found.tsx` —el límite más cercano era el raíz— y ese ofrecía «Ir al
 * resumen», que para un visitante anónimo es el dashboard: o sea un 307 a
 * `/login`. El recorrido acababa así: llegas desde Google a una licitación que
 * ya no está publicada, y el sitio te pide credenciales. Aquí el 404 se queda
 * dentro del layout público —con su cabecera, su pie y el CTA— y ofrece los dos
 * sitios desde los que se puede seguir buscando.
 *
 * `noindex` con `follow`: no es contenido que deba indexarse, pero sus enlaces
 * sí deben repartir autoridad hacia los hubs.
 */
export const metadata: Metadata = {
  title: "Página no encontrada",
  robots: { index: false, follow: true },
};

const DESTINOS = [
  { href: "/licitaciones", texto: "Licitaciones por comunidad autónoma" },
  { href: "/cpv", texto: "Licitaciones por código CPV" },
  { href: "/", texto: "Portada" },
];

export default function PublicoNotFound() {
  return (
    <section className="mx-auto grid w-full max-w-6xl items-center gap-x-14 gap-y-8 px-6 py-20 md:py-28 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <p className="font-display text-primary text-8xl leading-none font-semibold tracking-[-0.04em] md:text-9xl">
        404
      </p>
      <div>
        <h1 className={TITULO_PAGINA}>Esta página no existe</h1>
        <p className="text-muted-foreground mt-5 max-w-[58ch] text-base leading-relaxed text-pretty">
          Puede que el anuncio ya no esté publicado, o que la dirección esté mal escrita. Los anuncios públicos se
          pueden recorrer enteros desde los índices por comunidad autónoma y por código CPV.
        </p>
        <ul className="divide-divider border-divider mt-8 divide-y border-y">
          {DESTINOS.map((destino) => (
            <li key={destino.href}>
              <EnlaceIrPublico href={destino.href} className="py-3 text-base">
                {destino.texto}
              </EnlaceIrPublico>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
