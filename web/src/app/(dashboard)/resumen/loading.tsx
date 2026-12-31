import { Skeleton } from "@/components/ui/skeleton";
import { CARTA, FRANJA, LIENZO, MAPA, PORTADA, RAIZ } from "./_lib/marco";

/** Esqueleto de ruta del Resumen: el mapa ya dibujado, y el hueco de lo que se lee sobre él. */
export default function ResumenLoading() {
  return (
    <div className={RAIZ}>
      <div data-carta="" className={CARTA}>
        <div className={MAPA}>
          <div className={PORTADA}>
            <Skeleton className="text-tf-portada h-[2.06em] w-[6.5em]" />
            <Skeleton className="mt-3 h-10 w-72 @4xl:mt-5" />
            <Skeleton className="mt-4 h-12 w-48 @4xl:mt-5.5" />
          </div>
          <div className={LIENZO} />
        </div>
      </div>
      <div className={FRANJA} />
    </div>
  );
}
