/**
 * F4.2 — las cuatro cifras de arriba: lo ganado, el éxito, lo que viene y el
 * tiempo, cada una con su periodo anterior.
 *
 * **Presenta, no calcula** (ADR-014, invariante 1 de `web/AGENTS.md`): el
 * valor, el anterior, la diferencia, la `n`, el mínimo y el universo vienen
 * del backend. Por debajo del mínimo llega `valor: null` con una nota «Sin
 * base: …», y aquí se enseña esa nota en el sitio de la cifra — nunca un cero
 * ni un «—» mudo.
 *
 * Sobre cuántas oportunidades va siempre a la vista; el universo, plegado en «Cómo se calcula».
 * Cuatro tarjetas con tres líneas de metodología cada una tapaban la cifra, y
 * un `<details>` y no un `title`: el tooltip nativo no existe para teclado ni
 * táctil.
 *
 * Una cifra cuyo desglose vive en otra pantalla lleva sus enlaces (`enlaces`,
 * por `clave`): hoy el valor ponderado, cuyo reparto por trimestre se pinta en
 * Oportunidades › Rendimiento y no se repite aquí.
 */
import { EnlaceIr, REJILLA_DATOS, ROTULO_DATO } from "@/components/console/panel";
import { cn } from "@/lib/utils";
import { cuantasOportunidades, formatoCifra, lineaComparacion, tonoDelta, type Tarjeta } from "../_lib/formato";

const TONO_DELTA = {
  mejor: "text-success",
  peor: "text-destructive",
  igual: "text-muted-foreground",
} as const;

/** Adónde ir desde una cifra: su desglose, o lo que le falta. */
export interface EnlaceTarjeta {
  href: string;
  texto: string;
}

function TarjetaCifra({ tarjeta, enlaces = [] }: { tarjeta: Tarjeta; enlaces?: readonly EnlaceTarjeta[] }) {
  const cifra = tarjeta.valor != null ? formatoCifra(tarjeta.unidad, tarjeta.valor) : null;
  const comparacion = lineaComparacion(tarjeta);
  const tono = tonoDelta(tarjeta);
  return (
    <li className="bg-card flex min-w-0 flex-col gap-1 px-4 py-4 md:px-5">
      <h3 className={ROTULO_DATO}>{tarjeta.etiqueta}</h3>
      {cifra != null ? (
        <p className="font-display tf-tnum text-tf-display font-semibold">{cifra}</p>
      ) : (
        <p className="font-display text-tf-title text-muted-foreground font-semibold">Sin base</p>
      )}
      {comparacion ? (
        <p className={cn("tf-tnum text-tf-meta", tono ? TONO_DELTA[tono] : "text-muted-foreground")}>{comparacion}</p>
      ) : null}
      {tarjeta.nota ? <p className="text-tf-meta text-muted-foreground">{tarjeta.nota}</p> : null}
      {enlaces.map((enlace) => (
        <EnlaceIr key={enlace.href} href={enlace.href} className="self-start">
          {enlace.texto}
        </EnlaceIr>
      ))}
      <div className="text-tf-micro text-muted-foreground mt-auto pt-2">
        <span className="tf-tnum">
          Sobre {cuantasOportunidades(tarjeta.n ?? 0)}
          {(tarjeta.n_minimo ?? 1) > 1 ? ` (mínimo ${tarjeta.n_minimo})` : ""}
        </span>
        <details className="mt-1">
          <summary className="hover:text-foreground cursor-pointer select-none">Cómo se calcula</summary>
          <p className="mt-1 max-w-[80ch] leading-relaxed">{tarjeta.universo}</p>
        </details>
      </div>
    </li>
  );
}

export function TarjetasDireccion({
  tarjetas,
  enlaces,
}: {
  tarjetas: Tarjeta[];
  enlaces?: Partial<Record<string, readonly EnlaceTarjeta[]>>;
}) {
  if (tarjetas.length === 0) return null;
  return (
    <section aria-labelledby="direccion-resumen" className="grid">
      <h2 id="direccion-resumen" className="sr-only">
        Cifras del periodo
      </h2>
      <ul
        // Una sola cifra (aún sin cierres) ocupa la fila: el hueco de las otras tres se vería gris.
        className={cn(REJILLA_DATOS, "grid-cols-1", tarjetas.length > 1 && "sm:grid-cols-2 xl:grid-cols-4")}
        aria-label="Cifras de dirección"
      >
        {tarjetas.map((tarjeta) => (
          <TarjetaCifra key={tarjeta.clave} tarjeta={tarjeta} enlaces={enlaces?.[tarjeta.clave]} />
        ))}
      </ul>
    </section>
  );
}
