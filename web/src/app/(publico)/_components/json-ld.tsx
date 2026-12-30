import { serializarJsonLd } from "@/lib/jsonld";

/** Bloque de datos estructurados de una página pública. */
export function JsonLd({ datos }: { datos: unknown }) {
  return (
    <script
      type="application/ld+json"
      // Semgrep (react-dangerouslysetinnerhtml) sigue lo que entra por parámetro
      // hasta `__html`, pero `serializarJsonLd` escapa `<` y el texto no puede
      // cerrar el bloque: ver `lib/jsonld.ts`. Falso positivo.
      // nosemgrep
      dangerouslySetInnerHTML={{ __html: serializarJsonLd(datos) }}
    />
  );
}
