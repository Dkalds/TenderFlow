import Link from "next/link";
import { TituloLicitacion } from "@/components/titulo-licitacion";
import { ESTADO_LABELS, estaCerrada } from "@/lib/estados";
import { listarLicitaciones } from "@/lib/publico-api";
import { rutaLicitacion } from "@/lib/slug";
import { cn, formatCurrency, formatDate, ZONA_ES } from "@/lib/utils";
import { CONTENIDO } from "../_content/landing";
import { EnlaceIrPublico } from "./enlace-ir";
import { plazoPresentacion } from "./plazo";
import { PlazoEnFila } from "./plazo-en-visita";

/**
 * Los últimos anuncios publicados, en la hoja que monta sobre la banda del hero.
 *
 * La portada enseñaba una captura de un expediente inventado. TenderFlow vende
 * que el dato está ahí y está fresco, y para eso una foto vale menos que el
 * dato mismo: cinco expedientes reales, cada uno con su enlace a la ficha.
 *
 * Cumple ADR-014 por construcción: se pinta lo que devuelve
 * `GET /publico/licitaciones` y no se agrega, ordena ni completa nada. El orden
 * lo pone el backend (`ORDER BY fecha_publicacion DESC`, ver
 * `db/repositories/publico.py`), y por eso el rótulo dice «publicados» y no
 * «incorporados»: son cosas distintas y el endpoint no ofrece la segunda.
 *
 * Qué pasa cuando la API no contesta: nada especial, y es deliberado.
 * `listarLicitaciones` lanza ante un fallo de transporte o un 5xx y nadie lo
 * captura, así que la regeneración falla y Next conserva la copia buena. Un
 * `try/catch` aquí hornearía en la caché ISR una portada sin su prueba durante
 * la hora siguiente. Lo que sí se decide es el otro caso —la API respondió y no
 * hay nada— y ahí no se enseña un hueco: se devuelve `null`, igual que la franja.
 */
export async function UltimosPublicados() {
  const { items } = await listarLicitaciones({ limit: 5 });

  if (items.length === 0) {
    console.warn("[landing] últimos publicados omitidos: la API pública no devolvió anuncios");
    return null;
  }

  // Un solo instante para toda la lista: si cada fila leyera su reloj, dos
  // anuncios que cierran el mismo día podrían caer a distinto lado de la
  // medianoche dentro del mismo HTML.
  // eslint-disable-next-line react-hooks/purity -- componente de servidor: se pinta una vez
  const ahora = new Date();
  const masReciente = items[0].fecha_publicacion;

  return (
    <section aria-labelledby="ultimos-titulo" className="border-divider bg-card overflow-hidden rounded-xl border">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-5 pt-5 pb-4 sm:px-6">
        <h2 id="ultimos-titulo" className="font-display text-tf-title font-semibold">
          {CONTENIDO.ultimosTitulo}
        </h2>
        {masReciente && (
          <p className="text-muted-foreground text-xs">
            {CONTENIDO.ultimosFecha}{" "}
            <time dateTime={masReciente} className="text-foreground font-medium">
              {formatDate(masReciente, "es-ES", ZONA_ES)}
            </time>
          </p>
        )}
      </div>

      <ul className="divide-divider-subtle border-divider-subtle divide-y border-y">
        {items.map((lic) => {
          const plazo = plazoPresentacion(lic, ahora);
          const cerrada = plazo?.vencido || estaCerrada(lic.estado?.trim());
          const estado = ESTADO_LABELS[lic.estado?.trim() ?? ""];
          return (
            <li key={lic.ref}>
              <Link
                href={rutaLicitacion({ ccaa: lic.ccaa, titulo: lic.titulo, ref: lic.ref })}
                className="group hover:bg-primary-hover focus-visible:ring-ring grid gap-x-6 gap-y-1 px-5 py-3 transition-colors focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset sm:grid-cols-[minmax(0,1fr)_auto] sm:px-6"
              >
                <span className="min-w-0">
                  <span
                    className={cn(
                      "group-hover:text-primary block text-sm leading-snug font-medium text-pretty transition-colors",
                      cerrada && "text-muted-foreground",
                    )}
                  >
                    <TituloLicitacion titulo={lic.titulo} />
                  </span>
                  <span className="text-muted-foreground mt-1 flex flex-wrap gap-x-3 text-xs">
                    {lic.organo_contratacion && <span>{lic.organo_contratacion}</span>}
                    {lic.ccaa && lic.ccaa !== lic.organo_contratacion && <span>{lic.ccaa}</span>}
                    {estado && <span>{estado}</span>}
                  </span>
                </span>
                <span className="flex items-baseline gap-x-3 sm:flex-col sm:items-end sm:gap-y-1">
                  {lic.importe != null && (
                    <span className={cn("tf-tnum text-sm font-semibold", cerrada && "text-muted-foreground")}>
                      {formatCurrency(lic.importe)}
                    </span>
                  )}
                  {plazo && (
                    <span className="tf-tnum text-muted-foreground text-xs">
                      <PlazoEnFila
                        servido={plazo}
                        lic={{ fecha_limite: lic.fecha_limite, estado: lic.estado }}
                        cerrado="Cerrado el"
                      />
                    </span>
                  )}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>

      <EnlaceIrPublico href="/licitaciones" className="mx-5 my-3 sm:mx-6">
        {CONTENIDO.ultimosEnlace}
      </EnlaceIrPublico>
    </section>
  );
}
