import { cn } from "@/lib/utils";

/**
 * Coloca a sus hijos en un punto de su contenedor (`relative`), en px o en %.
 *
 * Un `style` que llegue en el HTML del servidor no se aplica (la CSP no lo deja),
 * así que el hueco lo hacen dos SVG vacíos: su ancho y su alto son atributos. La
 * capa deja pasar el ratón; el hijo que lo quiera lleva `pointer-events-auto`.
 */
export function Sitio({
  x = 0,
  y,
  className,
  children,
}: {
  x?: number | string;
  /** Sin `y`, los hijos ocupan todo el alto. */
  y?: number | string;
  className?: string;
  children: React.ReactNode;
}) {
  const fila = (
    <>
      <svg aria-hidden="true" width={x} height="0" className="flex-none" />
      {children}
    </>
  );
  if (y == null) return <span className={cn("pointer-events-none absolute inset-0 flex", className)}>{fila}</span>;
  return (
    <span className={cn("pointer-events-none absolute inset-0 flex flex-col", className)}>
      <svg aria-hidden="true" width="0" height={y} className="flex-none" />
      <span className="flex items-start">{fila}</span>
    </span>
  );
}
