import { LEGAL_RESPONSABLE } from "@/lib/legal";
import { CONTENIDO } from "../_content/landing";
import { FormularioSolicitud } from "./formulario-solicitud";

/**
 * Cierre de la portada, y el destino de los tres CTA. La banda pino vuelve, como
 * en el hero, y sigue en el pie: la página se abre y se cierra con el marco, y
 * lo único claro que queda es el formulario.
 */
export function CierreLanding() {
  return (
    <section className="bg-rail text-rail-foreground">
      <div className="mx-auto w-full max-w-6xl px-6 py-20 md:py-24">
        {/* `lg` y no `md`: a 768 px a la columna de texto le quedaban 152 px. */}
        <div className="grid gap-x-14 gap-y-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,28rem)]">
          <div>
            <h2 className="font-display max-w-[16ch] text-4xl leading-[1.05] font-semibold tracking-[-0.03em] text-balance md:text-5xl">
              {CONTENIDO.cierreTitulo}
            </h2>
            <p className="mt-6 max-w-[48ch] text-lg leading-relaxed text-pretty">{CONTENIDO.cierreTexto}</p>
            <p className="text-rail-muted mt-6 text-sm">{CONTENIDO.cierreNota}</p>
            {/* Quién hay detrás, en la misma pantalla en la que se pide un
                correo. Sólo si el entorno publica una identidad real:
                `lib/legal.ts` devuelve `null` cuando falta o cuando lleva un
                valor de relleno. */}
            {LEGAL_RESPONSABLE && (
              <p className="text-rail-muted mt-2 text-sm">
                {CONTENIDO.responsablePrefijo}{" "}
                <span className="text-rail-foreground font-medium">{LEGAL_RESPONSABLE}</span>
              </p>
            )}
          </div>
          {/* El destino del CTA, aquí mismo. Los tres botones saltan a este
              ancla en vez de abrir un cliente de correo. */}
          <FormularioSolicitud />
        </div>
      </div>
    </section>
  );
}
