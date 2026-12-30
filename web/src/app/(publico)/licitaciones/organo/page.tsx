import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { hubsOrganoAnunciables, obtenerHubs } from "@/lib/publico-api";
import { OG_IMAGE_COMPARTIDA, TWITTER_COMPARTIDO } from "@/lib/site";
import { listaJsonLd, migasJsonLd, serializarJsonLd } from "@/lib/jsonld";
import { rutaHubOrgano } from "@/lib/slug";
import { cn } from "@/lib/utils";
import { BandaPagina, EntradaBanda, HOJA_BANDA } from "../../_components/banda-pagina";
import { CierrePublico } from "../../_components/cierre-publico";
import { RankingHubs } from "../../_components/ranking-hubs";

/**
 * Índice de hubs por órgano de contratación (F6.5).
 *
 * Existe por lo mismo que `/licitaciones`: un hub que sólo está en el sitemap
 * se rastrea, pero nada le transmite autoridad. Lista los órganos de más de
 * diez anuncios (`hubsOrganoAnunciables`); el sitemap anuncia además los
 * pequeños, a los que llega autoridad desde sus fichas. Totales del backend
 * (ADR-014).
 */

const TITULO = "Licitaciones por órgano de contratación";
const DESCRIPCION =
  "Concursos públicos de tecnología agrupados por el órgano que los publica: ayuntamientos, consejerías, ministerios y entidades públicas.";

export const metadata: Metadata = {
  title: TITULO,
  description: DESCRIPCION,
  alternates: { canonical: "/licitaciones/organo" },
  openGraph: { ...OG_IMAGE_COMPARTIDA, title: TITULO, description: DESCRIPCION, url: "/licitaciones/organo" },
  twitter: { ...TWITTER_COMPARTIDO, title: TITULO, description: DESCRIPCION },
};

export const revalidate = 3600;

export default async function IndiceOrganos() {
  const organos = hubsOrganoAnunciables(await obtenerHubs());
  // Sin órganos con volumen no hay índice: contenido delgado, 404.
  if (organos.length === 0) notFound();

  const migas = [
    { nombre: "Inicio", ruta: "/" },
    { nombre: "Licitaciones", ruta: "/licitaciones" },
    { nombre: "Órganos de contratación", ruta: "/licitaciones/organo" },
  ];
  const entradas = organos.map((hub) => ({ titulo: hub.nombre, ruta: rutaHubOrgano(hub.slug) }));

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: serializarJsonLd([migasJsonLd(migas), listaJsonLd(TITULO, entradas)]),
        }}
      />

      <BandaPagina titulo={TITULO}>
        <EntradaBanda>{DESCRIPCION}</EntradaBanda>
      </BandaPagina>

      <div className="mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
        <RankingHubs
          filas={organos.map((hub) => ({
            href: rutaHubOrgano(hub.slug),
            nombre: hub.nombre,
            total: hub.total,
          }))}
          className={cn(HOJA_BANDA, "gap-x-16 md:columns-2")}
        />

        <CierrePublico ubicacion="indice-organo" />
      </div>
    </>
  );
}
