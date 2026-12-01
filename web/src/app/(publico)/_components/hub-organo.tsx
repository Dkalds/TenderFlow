import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { listarLicitaciones, obtenerHubs } from "@/lib/publico-api";
import { cn, formatNumber } from "@/lib/utils";
import { migasJsonLd, serializarJsonLd } from "@/lib/jsonld";
import { rutaPublicaDePagina } from "@/lib/paginacion-hubs";
import { esSlugOrgano, rutaHubOrgano } from "@/lib/slug";
import { ListadoLicitaciones } from "./listado-licitaciones";
import { Paginacion } from "./paginacion";
import { CierrePublico } from "./cierre-publico";
import { metadatosPublicos } from "./metadatos-publicos";
import { KICKER, TITULO_PAGINA } from "./piel-publica";

/**
 * Hub público por órgano de contratación (F6.5).
 *
 * Responde a quien busca «licitaciones <ayuntamiento>» desde un buscador. Usa
 * la misma allowlist de columnas que el resto de la superficie pública: el
 * listado sale de `/publico/licitaciones?organo=` y el nombre del órgano, de
 * `/publico/hubs` o del propio anuncio, así que la página no expone nada que
 * no viaje ya en cada ficha pública (`scripts/check_public_surface.py`).
 *
 * El nombre **no** se reconstruye desde el slug, al revés que el hub de CCAA:
 * un órgano es un nombre largo y con mayúsculas propias («Consejería de…»), y
 * adivinarlo desde `consejeria-de-…` daría un titular falso. Sale del hub si el
 * órgano lo tiene y, si no llega al umbral del índice (uno o dos anuncios), del
 * propio anuncio que lista: la página existe aunque no esté en el índice de
 * órganos. Sin anuncios es un 404.
 *
 * Lo sirven dos rutas con el mismo contenido: `licitaciones/organo/[slug]`
 * (página 1) y `hub-paginado/licitaciones/organo/[slug]/[pagina]`, a la que el
 * proxy reescribe `?p=N`. Ninguna de las dos lee la query, y por eso las dos
 * van a la caché ISR: ver `lib/paginacion-hubs.ts`.
 */

const POR_PAGINA = 50;

/**
 * El nombre del órgano y su tramo del listado, o `null` si no hay página.
 *
 * Metadatos y página lo piden con los mismos argumentos, así que Next sirve la
 * segunda petición de la memoria de la primera.
 */
async function organoDe(slug: string, pagina: number) {
  if (!esSlugOrgano(slug)) return null;
  const [{ organo }, listado] = await Promise.all([
    obtenerHubs(),
    listarLicitaciones({ organo: slug, limit: POR_PAGINA, offset: (pagina - 1) * POR_PAGINA }),
  ]);
  // Vacío = el backend contestó y no hay nada (p. ej. una página más allá de
  // la última). Un fallo de la API lanza en `listarLicitaciones` y la copia
  // ISR anterior se sigue sirviendo (ver `lib/publico-api.ts`).
  if (listado.items.length === 0) return null;
  const nombre = (organo ?? []).find((hub) => hub.slug === slug)?.nombre ?? listado.items[0].organo_contratacion;
  return nombre ? { nombre, ...listado } : null;
}

export async function metadatosHubOrgano(slug: string, pagina: number): Promise<Metadata> {
  const organo = await organoDe(slug, pagina);
  if (!organo) return {};

  const titulo = `Licitaciones de ${organo.nombre}`;
  const descripcion = `Concursos públicos de tecnología publicados por ${organo.nombre}: objeto, presupuesto y plazos, con enlace al anuncio oficial.`;
  return metadatosPublicos({
    titulo,
    descripcion: descripcion.slice(0, 160),
    // Canonical (y `og:url`) auto-referente incluyendo la página, en su forma
    // pública (`?p=N`), como los otros hubs.
    ruta: rutaPublicaDePagina(rutaHubOrgano(slug), pagina),
  });
}

export async function paginaHubOrgano(slug: string, pagina: number) {
  const organo = await organoDe(slug, pagina);
  if (!organo) notFound();
  const { nombre, items: licitaciones, total } = organo;

  const migas = [
    { nombre: "Inicio", ruta: "/" },
    { nombre: "Licitaciones", ruta: "/licitaciones" },
    { nombre: "Órganos de contratación", ruta: "/licitaciones/organo" },
    { nombre, ruta: rutaHubOrgano(slug) },
  ];

  return (
    <>
      <script
        type="application/ld+json"
        // Semgrep (react-dangerouslysetinnerhtml) sigue lo que entra por parámetro
        // hasta `__html`, pero `serializarJsonLd` escapa `<` y el texto no puede
        // cerrar el bloque: ver `lib/jsonld.ts`. Falso positivo.
        // nosemgrep
        dangerouslySetInnerHTML={{ __html: serializarJsonLd(migasJsonLd(migas)) }}
      />

      <div className="mx-auto w-full max-w-5xl px-6 py-12">
        {/* El rótulo de toda la superficie pública, con el total al lado: sin
            icono ni píldora. El total lo da el endpoint del listado; aquí no
            se cuenta nada. */}
        <p className={KICKER}>
          Por órgano de contratación · <span className="tf-tnum">{formatNumber(total)}</span> publicadas
        </p>
        <h1 className={cn(TITULO_PAGINA, "mt-3")}>Licitaciones de {nombre}</h1>
        <p className="text-muted-foreground mt-4 max-w-[62ch] text-base leading-relaxed">
          Concursos públicos con componente de tecnología enterprise publicados por {nombre}. Cada ficha enlaza al
          anuncio original del perfil del contratante.
        </p>

        <ListadoLicitaciones licitaciones={licitaciones} jsonLdNombre={`Licitaciones de ${nombre}`} />

        <Paginacion base={rutaHubOrgano(slug)} paginaActual={pagina} total={total} porPagina={POR_PAGINA} />

        <CierrePublico ubicacion="hub-organo" />
      </div>
    </>
  );
}
