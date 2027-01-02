/**
 * Cuánto falta para poder decir cuánto ganas: un círculo por cierre, lleno si se
 * ganó, hueco si se perdió y de puntos si aún no ha llegado. Y cómo traer de una
 * vez los que la empresa ya tenía antes de llegar aquí.
 */
import { BotonImportarHistorico } from "@/components/pursuits/importar-historico/boton";
import { cn, formatNumber } from "@/lib/utils";
import { enPalabras } from "../_lib/cumbre";
import { Bloque } from "./hoja-resultado";

export function CincoCierres({ ganadas, perdidas, minimo }: { ganadas: number; perdidas: number; minimo: number }) {
  const cierres = ganadas + perdidas;
  const faltan = minimo - cierres;
  const titulo =
    cierres === 0
      ? `Con ${enPalabras(minimo)} cierres sabrás cuánto ganas`
      : faltan === 1
        ? "Te falta un cierre para saber cuánto ganas"
        : `Te faltan ${enPalabras(faltan)} cierres para saber cuánto ganas`;
  return (
    <Bloque id="direccion-cinco" titulo={titulo}>
      <div aria-hidden="true" className="mt-5 flex flex-wrap gap-2">
        {Array.from({ length: minimo }, (_, i) => (
          <span
            key={i}
            className={cn(
              "border-muted-foreground size-8.5 rounded-full border-2",
              i < ganadas ? "border-primary bg-primary" : i >= cierres && "border-dashed",
            )}
          />
        ))}
      </div>
      <p className="text-tf-body text-muted-foreground mt-3 max-w-prose">
        {cierres === 0
          ? "Cada resultado que apuntes añade una capa a tu montaña."
          : `Llevas ${formatNumber(ganadas)} ${ganadas === 1 ? "ganada" : "ganadas"} y ${formatNumber(perdidas)} ${
              perdidas === 1 ? "perdida" : "perdidas"
            }. Con menos de ${enPalabras(minimo)}, un porcentaje te engañaría.`}{" "}
        Si llevas tus ofertas pasadas en una hoja de cálculo, súbelas de una vez.
      </p>
      <BotonImportarHistorico size="sm" className="mt-3" />
    </Bloque>
  );
}
