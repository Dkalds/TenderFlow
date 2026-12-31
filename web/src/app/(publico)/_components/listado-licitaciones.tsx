import { TituloLicitacion } from "@/components/titulo-licitacion";
import type { LicitacionPublica } from "@/lib/publico-api";
import { ESTADO_LABELS, estaCerrada } from "@/lib/estados";
import { listaJsonLd } from "@/lib/jsonld";
import { rutaLicitacion } from "@/lib/slug";
import { cn, formatCurrency } from "@/lib/utils";
import { EnlacePrecargaIntencion } from "./enlace-precarga-intencion";
import { JsonLd } from "./json-ld";
import { TITULO_BLOQUE } from "./piel-publica";
import { plazoPresentacion } from "./plazo";
import { PlazoEnFila } from "./plazo-en-visita";

/**
 * Listado de licitaciones para los hubs.
 *
 * Server Component sin estado de cliente: lo que un rastreador lee es el HTML
 * de la respuesta, así que cualquier filtro o paginación que exigiera
 * hidratación escondería el contenido justo de quien tiene que verlo.
 *
 * Emite además el `ItemList` de datos estructurados desde el **mismo** array
 * que pinta, para que no puedan divergir.
 *
 * La fila entera es el enlace (un rastreador y un dedo agradecen lo mismo:
 * un área de toque grande con un solo destino), y por eso no lleva flecha. Tiene
 * dos zonas: qué es y quién lo publica, y a la derecha lo que decide si interesa
 * —cuánto y hasta cuándo—, para que las cifras se comparen en columna. El enlace
 * se precarga solo ante una intención de abrirlo (`EnlacePrecargaIntencion`): las
 * fichas son ISR y precargar las cincuenta de la página al pintarla costaría
 * cincuenta renders en frío. Los valores son los que da el endpoint, tal cual
 * (ADR-014).
 *
 * Lo único que se traduce es la **presentación**, que no es derivar dato: el
 * código de estado se busca en `ESTADO_LABELS` —la API devuelve `AGR`/`EJEC` en
 * crudo y ninguna respuesta los traduce— y la fecha límite pasa por
 * `plazoPresentacion`, que dice si el plazo sigue abierto y cuántos días quedan.
 * Un código sin etiqueta no se pinta: a quien llega de un buscador no le dice
 * nada. Lo que ya no admite ofertas lleva título e importe en tinta suave, para
 * que al recorrer la lista destaque lo que todavía se puede ofertar.
 *
 * El endpoint da primero lo que está en plazo y marca cada anuncio (`en_plazo`):
 * con esa marca la lista se parte en dos grupos con su subtítulo. Si falta en
 * alguno (una API anterior al campo), va seguida y sin subtítulos.
 */

// shortcut: el grupo y la cifra «en plazo» son los de la copia ISR, reagrupar en el navegador si hay hubs con copias de días
function agrupar(licitaciones: LicitacionPublica[]): { rotulo: string | null; filas: LicitacionPublica[] }[] {
  if (licitaciones.some((lic) => lic.en_plazo == null)) return [{ rotulo: null, filas: licitaciones }];
  const resto = licitaciones.filter((lic) => !lic.en_plazo);
  // Sin fecha límite y sin resolver no se sabe si cerró: el subtítulo no lo afirma.
  const sinPlazo = resto.some((lic) => !lic.fecha_limite && !estaCerrada(lic.estado?.trim()));
  return [
    { rotulo: "En plazo", filas: licitaciones.filter((lic) => lic.en_plazo) },
    { rotulo: sinPlazo ? "Cerradas o sin plazo publicado" : "Cerradas", filas: resto },
  ].filter(({ filas }) => filas.length > 0);
}

const rutaDe = (lic: LicitacionPublica) => rutaLicitacion({ ccaa: lic.ccaa, titulo: lic.titulo, ref: lic.ref });

export function ListadoLicitaciones({
  licitaciones,
  jsonLdNombre,
  omitir = [],
  className,
}: {
  licitaciones: LicitacionPublica[];
  jsonLdNombre: string;
  /** Lo que ya dice el titular de la página: órgano, CPV o provincia que la fila no repite. */
  omitir?: readonly string[];
  className?: string;
}) {
  const entradas = licitaciones.map((lic) => ({ titulo: lic.titulo, ruta: rutaDe(lic) }));

  // Un solo instante para toda la lista: si cada fila leyera su reloj, dos
  // anuncios que cierran el mismo día podrían caer a distinto lado de la
  // medianoche dentro del mismo HTML.
  // eslint-disable-next-line react-hooks/purity -- componente de servidor: se pinta una vez
  const ahora = new Date();

  return (
    <>
      <JsonLd datos={listaJsonLd(jsonLdNombre, entradas)} />

      <div className={className}>
        {agrupar(licitaciones).map(({ rotulo, filas }) => {
          const Titulo = rotulo ? "h3" : "h2";
          return (
            <section key={rotulo} className="not-first:border-divider not-first:mt-4 not-first:border-t not-first:pt-8">
              {rotulo && <h2 className={cn(TITULO_BLOQUE, "pt-1 pb-2")}>{rotulo}</h2>}
              <ul className="divide-divider divide-y">
                {filas.map((lic) => {
                  const plazo = plazoPresentacion(lic, ahora);
                  const codigoEstado = lic.estado?.trim() ?? "";
                  const cerrada = plazo?.vencido || estaCerrada(codigoEstado);
                  // Bajo «En plazo», «Publicada» no añade nada.
                  const estado = lic.en_plazo && codigoEstado === "PUB" ? undefined : ESTADO_LABELS[codigoEstado];
                  const vista = (valor: string | null | undefined) => (valor && !omitir.includes(valor) ? valor : null);
                  const organo = vista(lic.organo_contratacion);
                  const cpv = vista(lic.cpv);
                  const provincia = vista(lic.provincia);
                  return (
                    <li key={lic.ref}>
                      <EnlacePrecargaIntencion
                        href={rutaDe(lic)}
                        className="group focus-visible:ring-ring hover:bg-primary-hover -mx-3 grid gap-x-10 gap-y-2 rounded-md px-3 py-4 transition-colors focus-visible:ring-2 focus-visible:outline-none md:grid-cols-[minmax(0,1fr)_auto]"
                      >
                        <div className="min-w-0">
                          <Titulo
                            className={cn(
                              "group-hover:text-primary text-base leading-snug font-semibold text-pretty transition-colors",
                              cerrada && "text-muted-foreground",
                            )}
                          >
                            <TituloLicitacion titulo={lic.titulo} />
                          </Titulo>
                          {(organo || cpv || provincia || estado) && (
                            <p className="text-muted-foreground mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                              {organo && <span>{organo}</span>}
                              {provincia && <span>{provincia}</span>}
                              {cpv && (
                                <span>
                                  CPV&nbsp;<span className="font-mono">{cpv}</span>
                                </span>
                              )}
                              {estado && (
                                <span className="border-divider text-tf-meta inline-flex rounded-md border px-2 py-0.5">
                                  {estado}
                                </span>
                              )}
                            </p>
                          )}
                        </div>
                        {(lic.importe != null || plazo) && (
                          <div className="flex flex-wrap items-baseline gap-x-4 md:flex-col md:items-end md:gap-y-1.5">
                            {lic.importe != null && (
                              <span
                                className={cn(
                                  "tf-tnum text-lg leading-snug font-semibold",
                                  cerrada && "text-muted-foreground",
                                )}
                              >
                                {formatCurrency(lic.importe)}
                              </span>
                            )}
                            {plazo && (
                              <span className="text-muted-foreground text-sm">
                                <PlazoEnFila
                                  servido={plazo}
                                  lic={{ fecha_limite: lic.fecha_limite, estado: lic.estado }}
                                  cerrado="Plazo cerrado el"
                                />
                              </span>
                            )}
                          </div>
                        )}
                      </EnlacePrecargaIntencion>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
    </>
  );
}
