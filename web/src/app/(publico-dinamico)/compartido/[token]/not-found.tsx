import type { Metadata } from "next";
import { EnlaceIrPublico } from "@/app/(publico)/_components/enlace-ir";
import { TITULO_PAGINA } from "@/app/(publico)/_components/piel-publica";

export const metadata: Metadata = {
  title: "El enlace ya no sirve",
  robots: { index: false, follow: false },
};

/**
 * Quien llega aquí tenía un enlace que le mandaron: el 404 público le hablaba de anuncios retirados y de
 * códigos CPV. La API no distingue caducado, retirado o mal copiado, así que se dicen los tres.
 */
export default function DossierNoDisponible() {
  return (
    <section className="mx-auto w-full max-w-6xl px-6 py-20 md:py-28">
      <h1 className={TITULO_PAGINA}>Este enlace ya no sirve</h1>
      <p className="text-muted-foreground mt-5 max-w-[52ch] text-lg leading-relaxed text-pretty">
        Era un dossier compartido. El enlace ha caducado, lo han retirado o se copió a medias. Pide uno nuevo a quien te
        lo envió.
      </p>
      <EnlaceIrPublico href="/" className="mt-8 text-base">
        Qué es Outvey
      </EnlaceIrPublico>
    </section>
  );
}
