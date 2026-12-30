import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { obtenerHubs } from "@/lib/publico-api";
import { OG_IMAGE_COMPARTIDA, TWITTER_COMPARTIDO } from "@/lib/site";
import { listaJsonLd, migasJsonLd, serializarJsonLd } from "@/lib/jsonld";
import { rutaHubCpv } from "@/lib/slug";
import { descripcionDivision } from "../_components/hub-cpv";
import { cn } from "@/lib/utils";
import { BandaPagina, EntradaBanda, HOJA_BANDA } from "../_components/banda-pagina";
import { CierrePublico } from "../_components/cierre-publico";
import { RankingHubs } from "../_components/ranking-hubs";

/**
 * Índice por código CPV.
 *
 * El CPV es el vocabulario común de contratación pública de la UE y buena parte
 * del público objetivo busca literalmente por código. Igual que
 * `/licitaciones`, este índice existe tanto para que la URL padre no devuelva
 * 404 como para que los hubs por código reciban enlaces internos.
 *
 * Los totales por código vienen del endpoint de hubs (ADR-014: aquí no se
 * agrega nada). Los códigos van agrupados por división porque es lo único que
 * tiene nombre: el endpoint no da el de cada código, y repetir el de la división
 * en seis filas parecía el nombre de seis cosas distintas.
 */

export const metadata: Metadata = {
  title: "Licitaciones por código CPV",
  description:
    "Concursos públicos de tecnología agrupados por código CPV, el vocabulario común de contratación pública de la Unión Europea.",
  alternates: { canonical: "/cpv" },
  openGraph: {
    ...OG_IMAGE_COMPARTIDA,
    title: "Licitaciones por código CPV",
    description: "Concursos públicos de tecnología agrupados por código CPV.",
    url: "/cpv",
  },
  twitter: {
    ...TWITTER_COMPARTIDO,
    title: "Licitaciones por código CPV",
    description: "Concursos públicos de tecnología agrupados por código CPV.",
  },
};

export const revalidate = 3600;

export default async function IndiceCpv() {
  const { cpv } = await obtenerHubs();

  // 404 solo cuando el backend afirma que no hay códigos con volumen. Un fallo
  // de la API ya no llega hasta aquí como lista vacía: `obtenerHubs` lanza, la
  // regeneración ISR falla y Next sigue sirviendo el índice anterior en vez de
  // reemplazarlo por un 404 que Google tardaría semanas en desandar.
  if (cpv.length === 0) notFound();

  // Las dos primeras cifras del código son su división. El endpoint da los hubs
  // por volumen y ese orden se conserva entre divisiones y dentro de cada una.
  const divisiones = [...new Set(cpv.map((hub) => hub.codigo.slice(0, 2)))];
  const maximo = Math.max(...cpv.map((hub) => hub.total));

  const migas = [
    { nombre: "Inicio", ruta: "/" },
    { nombre: "CPV", ruta: "/cpv" },
  ];
  const entradas = cpv.map((hub) => ({
    titulo: `CPV ${hub.codigo}`,
    ruta: rutaHubCpv(hub.codigo),
  }));

  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: serializarJsonLd([migasJsonLd(migas), listaJsonLd("Licitaciones por código CPV", entradas)]),
        }}
      />

      <BandaPagina titulo="Licitaciones por código CPV">
        <EntradaBanda>
          El CPV (Common Procurement Vocabulary) es la clasificación con la que la administración identifica el objeto
          de cada contrato. Estos son los códigos con actividad en TenderFlow, agrupados por división y ordenados por
          volumen dentro de cada una.
        </EntradaBanda>
      </BandaPagina>

      <div className="mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
        <div className={cn(HOJA_BANDA, "divide-divider divide-y")}>
          {divisiones.map((division) => {
            const nombre = descripcionDivision(division);
            return (
              <section
                key={division}
                aria-labelledby={`division-${division}`}
                className="grid gap-x-14 gap-y-4 py-7 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]"
              >
                <h2 id={`division-${division}`} className="self-start md:sticky md:top-24">
                  <span className="sr-only">División </span>
                  <span className="font-display tf-tnum text-primary block text-6xl leading-none font-semibold tracking-[-0.03em]">
                    {division}
                  </span>
                  {nombre && (
                    <span className="mt-3 block max-w-[24ch] text-lg leading-snug font-medium text-balance first-letter:uppercase">
                      {nombre}
                    </span>
                  )}
                </h2>
                <RankingHubs
                  codigo
                  maximo={maximo}
                  filas={cpv
                    .filter((hub) => hub.codigo.startsWith(division))
                    .map((hub) => ({
                      href: rutaHubCpv(hub.codigo),
                      nombre: hub.codigo,
                      total: hub.total,
                    }))}
                />
              </section>
            );
          })}
        </div>

        <p className="text-muted-foreground mt-8 text-sm">
          ¿Prefieres buscar por territorio?{" "}
          <Link href="/licitaciones" className="text-foreground font-medium underline underline-offset-4">
            Índice por comunidad autónoma
          </Link>
          .
        </p>

        <CierrePublico ubicacion="indice-cpv" />
      </div>
    </>
  );
}
