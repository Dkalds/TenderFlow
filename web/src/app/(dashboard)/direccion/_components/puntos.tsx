/** Un punto por oferta: lleno si se ganó, hueco si no. */
import { medidas } from "@/lib/medidas";
import { cn } from "@/lib/utils";

export function Puntos({
  llenos,
  total,
  columnas = total,
  etiqueta,
  className,
}: {
  llenos: number;
  total: number;
  /** Cuántos por fila. Varias filas de datos con las mismas columnas tienen puntos iguales. */
  columnas?: number;
  /** Lo que se lee en su lugar. Sin ella, la cifra ya está escrita al lado. */
  etiqueta?: string;
  className?: string;
}) {
  return (
    <span
      role={etiqueta ? "img" : undefined}
      aria-label={etiqueta}
      aria-hidden={etiqueta ? undefined : true}
      className={cn("grid", className)}
      ref={medidas({ "grid-template-columns": `repeat(${columnas}, minmax(0, var(--punto, 1fr)))` })}
    >
      {Array.from({ length: total }, (_, i) => (
        <span
          key={i}
          className={cn(
            "aspect-square rounded-full border-2",
            i < llenos ? "border-primary bg-primary" : "border-muted-foreground/50",
          )}
        />
      ))}
    </span>
  );
}
