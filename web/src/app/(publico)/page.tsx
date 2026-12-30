import type { Metadata } from "next";
import { OG_IMAGE_COMPARTIDA, SITE_NAME, SITE_URL, TWITTER_COMPARTIDO } from "@/lib/site";
import { LEGAL_RESPONSABLE } from "@/lib/legal";
import { serializarJsonLd } from "@/lib/jsonld";
import { CONTENIDO } from "./_content/landing";
import { FranjaDatos } from "./_components/franja-datos";
import { HeroLanding } from "./_components/landing-hero";
import { ComoFuncionaLanding } from "./_components/landing-como-funciona";
import { DatoLanding, FlujoLanding } from "./_components/landing-secciones";
import { FaqLanding } from "./_components/landing-faq";
import { ExplorarLanding } from "./_components/landing-explorar";
import { CierreLanding } from "./_components/landing-cierre";
import { UltimosPublicados } from "./_components/ultimos-publicados";

/**
 * Landing pública — la única página de TenderFlow que un buscador puede
 * indexar, y la primera pantalla de quien llega sin cuenta.
 *
 * El contenido es Server Component y no depende de hidratación: lo que un
 * rastreador lee es el HTML de la respuesta, y todo lo que haya que hidratar
 * para que aparezca el texto es texto que Google puede no ver. La única isla
 * cliente es el beacon de analytics del CTA (ver
 * `_components/enlace-solicitar-acceso.tsx`), cuyo ancla llega igualmente
 * renderizada desde el servidor; el formulario de solicitud es HTML nativo y
 * envía sin JavaScript.
 *
 * Ojo con la afirmación "sin JavaScript de cliente", que este comentario hacía
 * a secas y el build desmentía: es cierta de esta página, no del documento. El
 * layout raíz montaba los providers del dashboard —react-query, sesión,
 * tooltips— y con ellos ~170 KB comprimidos. Dejó de hacerlo, pero la
 * afirmación sólo se sostiene mientras nadie los devuelva ahí.
 *
 * Todo el movimiento es CSS puro (los primitivos `animate-in`/`tf-stagger` de
 * globals.css) y **ningún contenido depende del scroll para hacerse visible**:
 * una entrada al cargar termina sola; un reveal al hacer scroll dejaría texto
 * en `opacity: 0` para un rastreador que no scrollea. Tampoco queda ninguna
 * animación infinita.
 *
 * ## La composición
 *
 * Se abre y se cierra con el marco pino de la consola. En medio, papel y hoja
 * se alternan y cada bloque tiene la forma de lo que cuenta: el mapa de los
 * concursos en plazo, la hoja de anuncios, las tres decisiones con su pantalla,
 * lo que se hace después con el pliego, el muro de familias y la figura de los
 * pesos. Primero lo que se decide y luego de dónde sale. Lo que hace de imagen
 * es siempre dato del producto o su propia explicación, no un adorno.
 *
 * Hay un acceso a la solicitud en el hero, tras las decisiones, junto al origen
 * del dato y en el cierre: en móvil la cabecera no lleva botón.
 *
 * ## Qué queda en este fichero
 *
 * El orden de los bloques, los metadatos y el JSON-LD. Cada bloque vive en
 * `_components/landing-*.tsx` con el porqué de su composición al lado. La piel
 * que comparten con el resto de la superficie pública (los CTA, el titular de
 * página) está en `_components/piel-publica.ts`, y la que es solo de la portada
 * (el ancho, el titular de sección, la entrada del hero) en
 * `_components/landing-piel.ts`: es lo que impide que diverjan.
 *
 * `title.absolute` evita la plantilla `%s | TenderFlow` que declara el layout
 * raíz: en la portada duplicaría la marca ("TenderFlow … | TenderFlow") y se
 * comería caracteres del título en el resultado de búsqueda.
 */
/**
 * La landing consulta la API para la franja de cifras y el extracto de
 * anuncios, y declara `revalidate` igual que el resto de la superficie pública:
 * las dos llamadas ocurren al generar, no en cada visita. Hasta que el layout
 * raíz dejó de leer `headers()` esto no habría servido de nada — la app entera
 * se renderizaba por request.
 */
export const revalidate = 3600;

export const metadata: Metadata = {
  title: { absolute: CONTENIDO.metaTitle },
  description: CONTENIDO.metaDescription,
  alternates: { canonical: "/" },
  // `OG_IMAGE_COMPARTIDA` no es opcional: declarar `openGraph` aquí reemplaza
  // entero el del layout raíz, y sin esparcirla la portada —la página que la
  // gente comparte— se quedaría sin imagen de preview. Ver `@/lib/site`.
  openGraph: {
    ...OG_IMAGE_COMPARTIDA,
    title: CONTENIDO.metaTitle,
    description: CONTENIDO.metaDescription,
    url: "/",
  },
  twitter: {
    ...TWITTER_COMPARTIDO,
    title: CONTENIDO.metaTitle,
    description: CONTENIDO.metaDescription,
  },
};

/**
 * Datos estructurados.
 *
 * `FAQPage` se construye a partir del **mismo** array que pinta
 * `landing-faq.tsx`. Marcar como FAQ preguntas que no están visibles en la
 * página es una infracción explícita de las directrices de Google, y la forma
 * más fácil de cometerla es mantener dos listas.
 *
 * No hay `offers` ni `aggregateRating` en `SoftwareApplication`: no existe
 * pricing en el producto ni reseñas reales, y ambos son campos que Google
 * verifica contra la página. Inventarlos para conseguir una estrella en el
 * resultado es exactamente el fraude que penaliza.
 */
function datosEstructurados() {
  return {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        "@id": `${SITE_URL}/#organization`,
        name: SITE_NAME,
        url: SITE_URL,
        description: CONTENIDO.metaDescription,
        // El nombre legal sólo se declara si el entorno lo publica de verdad:
        // `lib/legal.ts` devuelve `null` tanto si falta como si lleva un valor
        // de relleno, y un `legalName` inventado en el JSON-LD sería la misma
        // mentira que el aviso legal con un placeholder dentro.
        ...(LEGAL_RESPONSABLE ? { legalName: LEGAL_RESPONSABLE } : {}),
      },
      {
        "@type": "WebSite",
        "@id": `${SITE_URL}/#website`,
        name: SITE_NAME,
        url: SITE_URL,
        publisher: { "@id": `${SITE_URL}/#organization` },
        inLanguage: "es-ES",
      },
      {
        "@type": "SoftwareApplication",
        name: SITE_NAME,
        applicationCategory: "BusinessApplication",
        operatingSystem: "Web",
        description: CONTENIDO.metaDescription,
        url: SITE_URL,
      },
      {
        "@type": "FAQPage",
        mainEntity: CONTENIDO.faq.map((f) => ({
          "@type": "Question",
          name: f.pregunta,
          acceptedAnswer: { "@type": "Answer", text: f.respuesta },
        })),
      },
    ],
  };
}

export default function LandingPage() {
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: serializarJsonLd(datosEstructurados()) }} />

      <HeroLanding />

      {/* La prueba, no la promesa: los expedientes reales montan sobre la banda y a su lado, las cifras del corpus. */}
      <div className="mx-auto grid w-full max-w-6xl grid-cols-1 items-start gap-x-14 gap-y-12 px-6 pb-20 md:pb-24 lg:grid-cols-[minmax(0,7fr)_minmax(0,4fr)]">
        <div className="relative -mt-16 md:-mt-20">
          <UltimosPublicados />
        </div>
        <FranjaDatos />
      </div>

      <ComoFuncionaLanding />
      <FlujoLanding />
      <DatoLanding />
      <FaqLanding />
      <ExplorarLanding />
      <CierreLanding />
    </>
  );
}
