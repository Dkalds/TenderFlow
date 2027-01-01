import { separarFormula } from "@/lib/formula-titulo";
import { cn } from "@/lib/utils";

/** Desde qué ancho el título va en una sola línea, y qué se hace con la fórmula. */
const UNA_LINEA = {
  siempre: { formula: "sr-only", puntos: "" },
  md: { formula: "md:sr-only", puntos: "hidden md:inline" },
  lg: { formula: "lg:sr-only", puntos: "hidden lg:inline" },
} as const;

/**
 * El título publicado, con su arranque administrativo en tinta suave.
 *
 * En una lista de títulos largos, media fila se va en «El objeto del contrato es
 * la contratación de…»: atenuado, la vista cae en lo que se compra. Donde el
 * título solo tiene una línea la fórmula la llenaría entera, así que ahí se
 * salta con «…»; el texto completo sigue en el DOM para el lector de pantalla.
 */
export function TituloLicitacion({ titulo, unaLinea }: { titulo: string; unaLinea?: keyof typeof UNA_LINEA }) {
  // Algunas plataformas agregadas publican el título con la entidad HTML escrita.
  const { formula, resto } = separarFormula(titulo.replaceAll("&nbsp;", " "));
  if (!formula) return resto;
  const recorte = unaLinea && UNA_LINEA[unaLinea];
  return (
    <>
      <span className={cn("text-muted-foreground font-normal", recorte?.formula)}>{formula}</span>
      {recorte && (
        <span aria-hidden="true" className={cn("text-muted-foreground font-normal", recorte.puntos)}>
          …{" "}
        </span>
      )}
      {resto}
    </>
  );
}
