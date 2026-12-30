import { solicitarAccesoHref } from "@/lib/contacto";
import { cn } from "@/lib/utils";
import { CONTENIDO } from "../_content/landing";
import { EnlaceSolicitarAcceso } from "./enlace-solicitar-acceso";
import { CTA_PRIMARIO } from "./piel-publica";

/**
 * Cierre de los hubs públicos.
 *
 * Los hubs son las páginas por las que de verdad se entra desde un buscador —la
 * portada la ve quien ya conoce la marca— y no tenían ninguna salida hacia el
 * producto: alguien llegaba desde Google, leía cincuenta anuncios y se iba. La
 * cabecera ya ofrece solicitar acceso desde que se corrigió el layout, pero un
 * botón de chrome no cierra nada; hace falta decir qué hay dentro que no esté
 * en la lista que se acaba de leer.
 *
 * Va en los hubs, en los índices y en la ficha, que es el otro final de
 * recorrido orgánico: quien la lee entera ya sabe si el contrato le interesa. En
 * móvil es además la única llamada a solicitar acceso de esas páginas, porque la
 * cabecera de una fila no tiene sitio para el botón.
 *
 * Las tres cosas que promete son las mismas que la landing, y existen: score de
 * oportunidad, baja de referencia por segmento y módulo competitivo.
 */
export function CierrePublico({ ubicacion }: { ubicacion: string }) {
  return (
    <aside className="dark bg-rail text-foreground mt-16 rounded-xl p-7 sm:flex sm:items-center sm:justify-between sm:gap-10 sm:p-10">
      <div className="max-w-[56ch]">
        <p className="font-display text-2xl leading-tight font-semibold tracking-[-0.02em] text-balance">
          {CONTENIDO.publicoCierreTitulo}
        </p>
        <p className="text-foreground/85 mt-3 text-base leading-relaxed text-pretty">{CONTENIDO.publicoCierreTexto}</p>
      </div>
      <EnlaceSolicitarAcceso
        href={solicitarAccesoHref()}
        ubicacion={ubicacion}
        className={cn(CTA_PRIMARIO, "mt-6 shrink-0 sm:mt-0")}
      >
        {CONTENIDO.ctaPrimario}
      </EnlaceSolicitarAcceso>
    </aside>
  );
}
