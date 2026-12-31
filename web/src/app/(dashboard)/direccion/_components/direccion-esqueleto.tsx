/**
 * El esqueleto de Resultado con la forma de la pantalla: la montaña sobre pino y
 * las tres respuestas debajo. Lo usan la ruta (`loading.tsx`) y la vista mientras
 * llega el cuadro, para que el relevo no mueva nada.
 */
import { Skeleton } from "@/components/ui/skeleton";

export function DireccionEsqueleto() {
  return (
    <div aria-hidden="true">
      <div className="dark bg-rail relative -mx-4 -mt-4 h-[36rem] md:-mx-6 md:-mt-5 lg:h-[560px]">
        <div className="space-y-4 px-4 pt-6 md:px-6">
          <Skeleton className="h-24 w-72 rounded-md lg:h-32 lg:w-[28rem]" />
          <Skeleton className="h-5 w-full max-w-md rounded-sm" />
          <Skeleton className="h-11 w-72 rounded-md" />
        </div>
        <div className="bg-cumbre-base absolute right-[24%] bottom-9 left-0 h-24" />
        <div className="bg-cumbre-meses absolute inset-x-0 bottom-0 h-9" />
      </div>
      <div className="grid gap-x-14 gap-y-9 pt-8 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.2fr)_minmax(0,1fr)]">
        {[0, 1, 2].map((i) => (
          <div key={i} className="space-y-4">
            <Skeleton className="h-8 w-3/4 rounded-md" />
            <Skeleton className="h-36 w-full rounded-md" />
          </div>
        ))}
      </div>
    </div>
  );
}
