import { getImageProps } from "next/image";
import { cn } from "@/lib/utils";
import type { CapturaLanding, PilarLanding } from "../_content/landing-tipos";
import radarAncha from "../_assets/radar-hero.webp";
import radarAnchaClaro from "../_assets/radar-hero-claro.webp";
import radarEstrecha from "../_assets/radar-hero-movil.webp";
import radarEstrechaClaro from "../_assets/radar-hero-movil-claro.webp";
import precio from "../_assets/precio.webp";
import precioClaro from "../_assets/precio-claro.webp";
import rivales from "../_assets/rivales.webp";
import rivalesClaro from "../_assets/rivales-claro.webp";
import { MarcoCaptura } from "./marco-captura";

/* Capturas del producto, con art direction.

   Una consola de escritorio completa reducida a los ~342 px de un móvil es
   ilegible: el texto de la tabla queda por debajo de 2 px. Por eso el Radar
   sirve en pantallas estrechas un recorte del panel de detalle, que es estrecho
   por naturaleza y cuenta la misma historia a un tamaño que se lee. Las otras
   dos ya son estrechas y valen para cualquier pantalla.

   Va con `<picture>` y no con dos `<Image>` y clases `hidden`, porque con CSS
   el navegador se descarga las dos variantes; aquí sólo baja la que aplica.
   Las dimensiones se declaran en el `<source>` para que el navegador reserve la
   caja correcta antes de decodificar y no haya salto. Sin `priority`: están por
   debajo del fold.

   Cada recorte va en los dos temas, elegidos por `prefers-color-scheme`, que es
   lo que sigue la portada (`next-themes` con `defaultTheme="system"`, sin
   selector propio). shortcut: quien eligió tema a mano en la consola ve la
   portada en ese tema y la captura en el de su sistema; pasarlo a la clase
   `dark` si la portada llega a tener selector de tema. Las capturas las
   regenera `e2e/capturas-landing.spec.ts`. */
type Imagen = typeof radarAncha;
type Temas = { oscura: Imagen; clara: Imagen };

const CAPTURAS: Record<CapturaLanding, { ancha?: Temas; estrecha: Temas }> = {
  radar: {
    ancha: { oscura: radarAncha, clara: radarAnchaClaro },
    estrecha: { oscura: radarEstrecha, clara: radarEstrechaClaro },
  },
  precio: { estrecha: { oscura: precio, clara: precioClaro } },
  rivales: { estrecha: { oscura: rivales, clara: rivalesClaro } },
};

const SIZES_ANCHA = "(min-width: 1152px) 1104px, calc(100vw - 3rem)";
const SIZES_ESTRECHA = "(min-width: 640px) 28rem, calc(100vw - 3rem)";
const OSCURO = "(prefers-color-scheme: dark)";
const ANCHA = "(min-width: 640px)";

export function CapturaProducto({ pilar, className }: { pilar: PilarLanding; className?: string }) {
  const { ancha, estrecha } = CAPTURAS[pilar.captura];
  const alt = pilar.capturaAlt;
  const {
    props: { srcSet: estrechaClara, ...resto },
  } = getImageProps({ alt, src: estrecha.clara, sizes: SIZES_ESTRECHA });

  /* `sizes` va también en el `<source>`: sin él el navegador asume 100vw y se
     descarga la variante de 3840 px para un hueco de 1104. Gana el primero que
     casa, así que van de más a menos específico. */
  const fuente = (media: string, src: Imagen, sizes: string) => (
    <source
      media={media}
      srcSet={getImageProps({ alt, src, sizes }).props.srcSet}
      sizes={sizes}
      width={src.width}
      height={src.height}
    />
  );

  return (
    <MarcoCaptura etiqueta={pilar.capturaEtiqueta} className={className}>
      {/* Los recortes de la ficha van a ras de texto; el Radar es una pantalla entera. */}
      <picture className={cn("block", !ancha && "p-3")}>
        {ancha && fuente(`${ANCHA} and ${OSCURO}`, ancha.oscura, SIZES_ANCHA)}
        {ancha && fuente(ANCHA, ancha.clara, SIZES_ANCHA)}
        {fuente(OSCURO, estrecha.oscura, SIZES_ESTRECHA)}
        {/* `style`: el que pone `getImageProps` lo bloquea la CSP, con un error en la consola por captura. */}
        <img
          {...resto}
          srcSet={estrechaClara}
          alt={alt}
          loading="lazy"
          style={undefined}
          className="h-auto w-full"
        />
      </picture>
    </MarcoCaptura>
  );
}
