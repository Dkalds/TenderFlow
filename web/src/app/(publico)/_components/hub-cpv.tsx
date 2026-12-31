import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { listarLicitaciones, obtenerHubs } from "@/lib/publico-api";
import { migasJsonLd } from "@/lib/jsonld";
import { rutaPublicaDePagina } from "@/lib/paginacion-hubs";
import { rutaHubCpv } from "@/lib/slug";
import { BandaPagina, EntradaBanda, HOJA_BANDA, TotalBanda } from "./banda-pagina";
import { JsonLd } from "./json-ld";
import { ListadoLicitaciones } from "./listado-licitaciones";
import { Paginacion } from "./paginacion";
import { enPlazoDelHub } from "./plazo";
import { CierrePublico } from "./cierre-publico";
import { metadatosPublicos, tituloParaMetadatos } from "./metadatos-publicos";

/**
 * Hub por código CPV.
 *
 * El CPV es el vocabulario común de contratación pública de la UE, y buena
 * parte del público objetivo busca literalmente por código ("licitaciones CPV
 * 72000000"). El segmento acepta un prefijo, así que `/cpv/72` cubre la
 * división entera y `/cpv/72222300` un código concreto.
 *
 * Lo sirven dos rutas con el mismo contenido: `cpv/[codigo]` (página 1) y
 * `hub-paginado/cpv/[codigo]/[pagina]`, a la que el proxy reescribe `?p=N`.
 * Ninguna de las dos lee la query, y por eso las dos van a la caché ISR: ver
 * `lib/paginacion-hubs.ts`.
 */

const POR_PAGINA = 50;

/**
 * Etiqueta de la división CPV.
 *
 * Es una tabla, sí, pero no de las que prohíbe el invariante 3: el CPV es una
 * nomenclatura pública y estable de la UE, no un dato que el backend calcule.
 * Son las 45 divisiones con su denominación oficial; la 30, la 32 y la 72,
 * abreviadas. El nombre de un código completo lo da la API.
 */
const DIVISIONES: Record<string, string> = {
  "03": "productos de la agricultura, ganadería, pesca, silvicultura y productos afines",
  "09": "derivados del petróleo, combustibles, electricidad y otras fuentes de energía",
  "14": "productos de la minería, de metales de base y productos afines",
  "15": "alimentos, bebidas, tabaco y productos afines",
  "16": "maquinaria agrícola",
  "18": "prendas de vestir, calzado, artículos de viaje y accesorios",
  "19": "piel y textiles, materiales de plástico y caucho",
  "22": "impresos y productos relacionados",
  "24": "productos químicos",
  "30": "equipo de oficina y de informática",
  "31": "máquinas, aparatos, equipo y productos consumibles eléctricos; iluminación",
  "32": "equipos de comunicaciones y telecomunicaciones",
  "33": "equipamiento y artículos médicos, farmacéuticos y de higiene personal",
  "34": "equipos de transporte y productos auxiliares",
  "35": "equipo de seguridad, extinción de incendios, policía y defensa",
  "37": "instrumentos musicales, artículos deportivos, juegos, juguetes, artículos de artesanía, materiales artísticos y accesorios",
  "38": "equipo de laboratorio, óptico y de precisión (excepto gafas)",
  "39": "mobiliario (incluido el de oficina), complementos de mobiliario, aparatos electrodomésticos (excluida la iluminación) y productos de limpieza",
  "41": "agua recogida y depurada",
  "42": "maquinaria industrial",
  "43": "maquinaria para la minería y la explotación de canteras y equipo de construcción",
  "44": "estructuras y materiales de construcción; productos auxiliares para la construcción (excepto aparatos eléctricos)",
  "45": "trabajos de construcción",
  "48": "paquetes de software y sistemas de información",
  "50": "servicios de reparación y mantenimiento",
  "51": "servicios de instalación (excepto software)",
  "55": "servicios comerciales al por menor de hostelería y restauración",
  "60": "servicios de transporte (excluido el transporte de residuos)",
  "63": "servicios de transporte complementarios y auxiliares; servicios de agencias de viajes",
  "64": "servicios de correos y telecomunicaciones",
  "65": "servicios públicos",
  "66": "servicios financieros y de seguros",
  "70": "servicios inmobiliarios",
  "71": "servicios de arquitectura, construcción, ingeniería e inspección",
  "72": "servicios de tecnologías de la información",
  "73": "servicios de investigación y desarrollo y servicios de consultoría conexos",
  "75": "servicios de administración pública, defensa y servicios de seguridad social",
  "76": "servicios relacionados con la industria del gas y del petróleo",
  "77": "servicios agrícolas, forestales, hortícolas, acuícolas y apícolas",
  "79": "servicios a empresas: legislación, mercadotecnia, asesoría, selección de personal, imprenta y seguridad",
  "80": "servicios de enseñanza y formación",
  "85": "servicios de salud y asistencia social",
  "90": "servicios de alcantarillado, basura, limpieza y medio ambiente",
  "92": "servicios de esparcimiento, culturales y deportivos",
  "98": "otros servicios comunitarios, sociales o personales",
};

export function descripcionDivision(codigo: string): string | null {
  return DIVISIONES[codigo.slice(0, 2)] ?? null;
}

/**
 * El titular del código y su tramo del listado, o `null` si no hay página.
 *
 * Metadatos y página lo piden con los mismos argumentos, así que Next sirve la
 * segunda petición de la memoria de la primera.
 */
async function listadoDe(codigo: string, pagina: number) {
  // El backend valida el formato, pero comprobarlo aquí evita una llamada de
  // red por cada URL inventada que un rastreador se encuentre por ahí.
  if (!/^\d{2,8}$/.test(codigo)) return null;
  const listado = await listarLicitaciones({
    cpv: codigo,
    limit: POR_PAGINA,
    offset: (pagina - 1) * POR_PAGINA,
  });
  // Vacío = el backend contestó y no hay nada bajo ese prefijo (o la página
  // está más allá de la última). Un fallo de la API no llega aquí:
  // `listarLicitaciones` lanza, la regeneración ISR falla y el hub anterior se
  // sigue sirviendo (ver `lib/publico-api.ts`).
  if (listado.items.length === 0) return null;

  const division = descripcionDivision(codigo);
  // No vale el primero sin mirar: hasta el siguiente refresco de la vista por la que filtra la API,
  // el listado puede traer un anuncio que ya cambió de CPV.
  const nombre =
    codigo.length === 8
      ? listado.items.find((lic) => lic.cpv?.startsWith(codigo))?.cpv_nombre
      : codigo.length === 2
        ? division
        : null;
  return { ...listado, division, nombre, titulo: `Licitaciones CPV ${codigo}${nombre ? `: ${nombre}` : ""}` };
}

export async function metadatosHubCpv(codigo: string, pagina: number): Promise<Metadata> {
  const listado = await listadoDe(codigo, pagina);
  if (!listado) return {};

  const nombre = listado.nombre ?? listado.division;
  const conNombre = `Concursos públicos con código CPV ${codigo} — ${nombre}. Objeto, órgano de contratación, presupuesto y plazos.`;
  // Hay nombres de hasta 172 caracteres, y la descripción tiene 160.
  const descripcion =
    nombre && conNombre.length <= 160
      ? conNombre
      : `Concursos públicos con código CPV ${codigo}: objeto, órgano de contratación, presupuesto y plazos.`;

  return metadatosPublicos({
    titulo: tituloParaMetadatos(listado.titulo),
    descripcion,
    // Canonical (y `og:url`) auto-referente incluyendo la página, y en su forma
    // pública (`?p=N`) aunque se sirva desde el segmento interno: si todas
    // apuntaran a la primera, Google descartaría el resto junto con sus enlaces
    // a las fichas.
    ruta: rutaPublicaDePagina(rutaHubCpv(codigo), pagina),
  });
}

export async function paginaHubCpv(codigo: string, pagina: number) {
  const listado = await listadoDe(codigo, pagina);
  if (!listado) notFound();
  const { titulo, nombre, division, items: licitaciones, total } = listado;
  const hub = (await obtenerHubs()).cpv.find((h) => h.codigo === codigo);

  const migas = [
    { nombre: "Inicio", ruta: "/" },
    { nombre: `CPV ${codigo}`, ruta: rutaHubCpv(codigo) },
  ];

  return (
    <>
      <JsonLd datos={migasJsonLd(migas)} />

      {/* Espacio duro: el código no se separa de su sigla al partir el titular. */}
      <BandaPagina titulo={titulo.replace("CPV ", "CPV\u00a0")}>
        <EntradaBanda>
          Concursos públicos clasificados bajo el código CPV {codigo}
          {!nombre && division && (
            <>
              {" "}
              (división {codigo.slice(0, 2)}, <span className="text-foreground font-medium">{division}</span>)
            </>
          )}
          , publicados por órganos de contratación españoles. Cada ficha enlaza al anuncio original del perfil del
          contratante.
        </EntradaBanda>
        <TotalBanda total={total} enPlazo={enPlazoDelHub(hub, licitaciones, total)} />
      </BandaPagina>

      <div className="mx-auto w-full max-w-6xl px-4 pb-16 sm:px-6">
        <ListadoLicitaciones
          licitaciones={licitaciones}
          jsonLdNombre={titulo}
          omitir={[codigo]}
          className={HOJA_BANDA}
        />

        <Paginacion base={rutaHubCpv(codigo)} paginaActual={pagina} total={total} porPagina={POR_PAGINA} />

        <CierrePublico ubicacion="hub-cpv" />
      </div>
    </>
  );
}
