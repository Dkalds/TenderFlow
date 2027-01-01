"use client";

/** Lo que comparten las pantallas que abren con una banda de marco: su frase, sus cifras y el recuadro de los vacíos. */
import { SUPERFICIE_PANEL } from "@/components/console/superficie";
import { Pista } from "@/components/ui/pista";
import { cn } from "@/lib/utils";

/** Qué hay y, debajo, lo que pide atención: en amarillo si espera por alguien. */
export function FraseBanda({
  primera,
  segunda,
  espera = false,
}: {
  primera: string;
  segunda?: string | null;
  espera?: boolean;
}) {
  return (
    // Con poco alto (un portátil) la banda encoge y el titular baja de talla.
    <h2 className="font-display text-tf-hero md:text-tf-titular [@media(max-height:52rem)]:text-tf-hero font-semibold text-balance">
      <span className="block">{primera}</span>{" "}
      {segunda ? <span className={cn("block", espera ? "text-sol" : "text-orilla")}>{segunda}</span> : null}
    </h2>
  );
}

/** La lista de cifras de la banda: en línea bajo la frase, y a la derecha y en grande desde `xl`. */
export function CifrasBanda({ children }: { children: React.ReactNode }) {
  return <dl className="flex flex-wrap gap-x-5 gap-y-1 xl:justify-end xl:gap-8 xl:text-right">{children}</dl>;
}

/** Lo que va en lugar de la vista: su vacío o su error. */
export function Recuadro({ children }: { children: React.ReactNode }) {
  return (
    <div className="px-4 py-6 md:px-6">
      <div className={cn(SUPERFICIE_PANEL, "p-6")}>{children}</div>
    </div>
  );
}

export function CifraBanda({
  rotulo,
  valor,
  detalle,
  nota,
  espera = false,
}: {
  rotulo: string;
  valor: string;
  detalle: string;
  /** Lo que no cabe callar de la cifra: qué deja fuera, o qué parte pide algo (`espera`). */
  nota?: string | null;
  espera?: boolean;
}) {
  return (
    <Pista contenido={detalle}>
      {/* `justify-end` en columna invertida es arriba: con nota o sin ella, los números van a la misma altura. */}
      <div className="flex flex-row-reverse items-baseline gap-1.5 xl:flex-col-reverse xl:items-end xl:justify-end xl:gap-0">
        <dt className="text-tf-body">
          {rotulo}
          {nota ? (
            <span className={cn("text-tf-meta block text-balance xl:max-w-52", espera && "text-sol")}>{nota}</span>
          ) : null}
          <span className="sr-only">. {detalle}</span>
        </dt>
        <dd className="tf-tnum font-display text-tf-title xl:text-tf-display font-semibold whitespace-nowrap">
          {valor}
        </dd>
      </div>
    </Pista>
  );
}
