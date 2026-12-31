import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { listarLicitaciones, obtenerHubs } from "@/lib/publico-api";
import { nombreEnMapa } from "@/components/charts/mapa-espana";
import { migasJsonLd } from "@/lib/jsonld";
import { rutaPublicaDePagina } from "@/lib/paginacion-hubs";
import { CCAA_SIN_ASIGNAR, rutaHubCcaa } from "@/lib/slug";
import { BandaPagina, EntradaBanda, HOJA_BANDA, TotalBanda } from "./banda-pagina";
import { Costa } from "./costa";
import { JsonLd } from "./json-ld";
import { ListadoLicitaciones } from "./listado-licitaciones";
import { Paginacion } from "./paginacion";
import { enPlazoDelHub } from "./plazo";
import { CierrePublico } from "./cierre-publico";
import { metadatosPublicos } from "./metadatos-publicos";

/**
 * Hub de licitaciones por comunidad autónoma.
 *
 * Responde a la consulta más frecuente del sector —"licitaciones <provincia>"—
 * y es la página que reparte autoridad hacia las fichas individuales.
 *
 * El segmento es un **slug** y la traducción al valor real de la columna la
 * hace Postgres (`_ccaa_slug_sql` en `db/repositories/publico.py`). Aquí no hay
 * tabla de nombres: el invariante 3 de `web/AGENTS.md` prohíbe hardcodear en el
 * cliente listas que el backend debe proveer, y una tabla escrita a mano
 * divergiría en cuanto la fuente publicara una grafía nueva.
 *
 * Lo sirven dos rutas con el mismo contenido: `licitaciones/[ccaa]` (página 1)
 * y `hub-paginado/licitaciones/[ccaa]/[pagina]`, a la que el proxy reescribe
 * `?p=N`. Ninguna de las dos lee la query, y por eso las dos van a la caché
 * ISR: ver `lib/paginacion-hubs.ts`.
 */

const POR_PAGINA = 50;

const SIN_COMUNIDAD = "sin comunidad autónoma asignada";

/**
 * El nombre de la comunidad y su tramo del listado, o `null` si no hay página.
 *
 * El nombre sale de un anuncio y no del slug, que ha perdido las tildes. Como en
 * el hub por órgano, metadatos y página comparten la petición.
 */
async function comunidadDe(ccaa: string, pagina: number) {
  const [hubs, listado] = await Promise.all([
    obtenerHubs(),
    listarLicitaciones({ ccaa, limit: POR_PAGINA, offset: (pagina - 1) * POR_PAGINA }),
  ]);
  if (listado.items.length === 0) return null;
  const deLaFuente = listado.items[0].ccaa;
  const nombre = ccaa === CCAA_SIN_ASIGNAR || !deLaFuente ? SIN_COMUNIDAD : nombreEnMapa(deLaFuente);
  const hub = hubs.ccaa.find((h) => h.slug === ccaa);
  return { nombre, enPlazo: enPlazoDelHub(hub, listado.items, listado.total), ...listado };
}

export async function metadatosHubCcaa(ccaa: string, pagina: number): Promise<Metadata> {
  const comunidad = await comunidadDe(ccaa, pagina);
  if (!comunidad) return {};
  const { nombre } = comunidad;
  const titulo = `Licitaciones de tecnología en ${nombre}`;
  const descripcion = `Concursos públicos de tecnología en ${nombre}: objeto, órgano de contratación, presupuesto y plazos, con enlace al anuncio oficial.`;

  return metadatosPublicos({
    titulo,
    descripcion: descripcion.slice(0, 160),
    // Canonical (y `og:url`) auto-referente **incluyendo la página**, y en su
    // forma pública (`?p=N`) aunque esta página se sirva desde el segmento
    // interno. Apuntar todas las páginas a la primera es el error clásico:
    // Google descarta las demás y con ellas los enlaces a las fichas que solo
    // aparecen ahí.
    ruta: rutaPublicaDePagina(rutaHubCcaa(ccaa), pagina),
  });
}

export async function paginaHubCcaa(ccaa: string, pagina: number) {
  const comunidad = await comunidadDe(ccaa, pagina);

  // Un hub vacío es contenido delgado por definición: no hay nada que indexar
  // y, si Google lo rastrea, cuenta como página de baja calidad del dominio.
  // Un 404 es la respuesta correcta — pero solo cuando "vacío" es una respuesta
  // del backend y no un fallo de red disfrazado. `listarLicitaciones` lanza en
  // ese segundo caso (ver `lib/publico-api.ts`), de modo que la revalidación
  // horaria no puede sustituir un hub bueno por un 404 indexable. Una página
  // más allá de la última también llega vacía, y también es un 404.
  if (!comunidad) notFound();
  const { nombre, enPlazo, items: licitaciones, total } = comunidad;

  const migas = [
    { nombre: "Inicio", ruta: "/" },
    { nombre, ruta: rutaHubCcaa(ccaa) },
  ];

  return (
    <>
      <JsonLd datos={migasJsonLd(migas)} />

      <BandaPagina
        titulo={`Licitaciones de tecnología en ${nombre}`}
        lado={<Costa tierra comunidad={nombre} className="hidden lg:block" />}
      >
        <EntradaBanda>
          Concursos públicos con componente de tecnología enterprise publicados por órganos de contratación{" "}
          {nombre === SIN_COMUNIDAD ? "sin comunidad asignada en la fuente" : `de ${nombre}`}. Cada ficha enlaza al
          anuncio original del perfil del contratante.
        </EntradaBanda>
        <TotalBanda total={total} enPlazo={enPlazo} />
      </BandaPagina>

      <div className="mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
        <ListadoLicitaciones
          licitaciones={licitaciones}
          jsonLdNombre={`Licitaciones en ${nombre}`}
          omitir={[nombre]}
          className={HOJA_BANDA}
        />

        <Paginacion base={rutaHubCcaa(ccaa)} paginaActual={pagina} total={total} porPagina={POR_PAGINA} />

        <CierrePublico ubicacion="hub-ccaa" />
      </div>
    </>
  );
}
