import type { LicitacionPublica } from "@/lib/publico-api";
import { fuenteOrigen } from "@/lib/fuentes";
import { fechaOpcional } from "./ficha-formato";

/**
 * Atribución de la fuente.
 *
 * No es cortesía: la Ley 37/2007 condiciona la reutilización a citar la fuente
 * e indicar la fecha de la última actualización, así que este bloque es un
 * requisito legal de la página, no un pie de página opcional. La fecha se pinta
 * sólo si existe — una atribución con un guion donde va la actualización no
 * cumple el requisito, y fingirla sería peor.
 *
 * El enlace al anuncio oficial está en `PanelAnuncio`, siempre a la vista.
 */
export function AtribucionFuente({ lic }: { lic: LicitacionPublica }) {
  const actualizado = fechaOpcional(lic.actualizado);
  // La fuente de verdad, no «PLACSP o TED»: un anuncio de PSCP, Euskadi o
  // Galicia citaba a PLACSP, y la cita es lo que exige la ley.
  const fuente = fuenteOrigen(lic.fuente)?.nombre ?? "la plataforma de contratación de origen";

  return (
    <p className="text-muted-foreground mt-8 max-w-[68ch] text-sm leading-relaxed">
      Fuente: <span className="text-foreground font-medium">{fuente}</span>. Datos reutilizados al amparo de la Ley
      37/2007. {actualizado && <>Última actualización: {actualizado}.</>}
    </p>
  );
}
