import { Skeleton } from "@/components/ui/skeleton";

/**
 * Esqueleto de ruta del Radar, con las mismas cotas que `RadarView`: título y
 * bandejas, la lista de filas de 60 px sobre la tarjeta, el pie de estado de
 * 34 px y, desde `xl`, el inspector de 432 px con su borde.
 *
 * Sin `"use client"`: un `loading.tsx` de servidor no carga JavaScript para
 * pintarse.
 */
export default function RadarLoading() {
  return (
    <div className="flex h-full min-h-0">
      <section className="xl:border-divider flex min-w-0 flex-1 flex-col xl:border-r">
        <div className="border-divider flex-none border-b">
          <div className="px-4 pt-3 pb-1 md:px-3.5 md:pt-4 md:pb-2 [@media(max-height:42rem)]:pt-2 [@media(max-height:42rem)]:pb-0">
            <div className="font-display text-tf-title md:text-tf-display [@media(max-height:42rem)]:text-tf-title flex h-[1lh] min-h-8 items-center md:min-h-0">
              <Skeleton className="h-[0.8em] w-28 rounded-sm" />
            </div>
            <div className="text-tf-body hidden h-[1lh] items-center md:flex [@media(max-height:42rem)]:hidden">
              <Skeleton className="h-3 w-80 max-w-full rounded-sm" />
            </div>
          </div>
          <div className="flex h-9 items-center gap-1 overflow-hidden px-1 md:px-0.5">
            {Array.from({ length: 5 }, (_, index) => (
              <span key={index} className="flex-none px-3">
                <Skeleton className="h-3 w-16 rounded-sm" />
              </span>
            ))}
          </div>
        </div>
        <div className="bg-card min-h-0 flex-1 overflow-hidden">
          {Array.from({ length: 10 }, (_, index) => (
            <div
              key={index}
              data-slot="fila-esqueleto"
              className="border-divider-subtle flex h-15 items-center gap-3 border-b px-4 md:px-3.5"
            >
              <Skeleton className="h-9 w-12 flex-none rounded-md" />
              <Skeleton className="h-3 w-3/5 rounded-sm" />
            </div>
          ))}
        </div>
        <div className="border-divider bg-card flex h-[34px] flex-none items-center border-t px-3 md:px-3.5">
          <Skeleton className="h-3 w-48 rounded-sm" />
        </div>
      </section>
      <aside className="bg-card hidden w-[432px] flex-none flex-col gap-3 p-4.5 xl:flex">
        <Skeleton className="h-14 w-18 rounded-md" />
        <Skeleton className="h-5 w-3/4 rounded-sm" />
        <Skeleton className="h-40 w-full rounded-md" />
      </aside>
    </div>
  );
}
