import type { Metadata } from "next";
import { EnlaceIrPublico } from "../_components/enlace-ir";
import { metadatosPublicos } from "../_components/metadatos-publicos";
import { MuroFamilias } from "../_components/muro-familias";
import { PaginaEvidencia } from "../_components/pagina-evidencia";
import { CoberturaDeclarada, SeccionPartida } from "./_components/cobertura-declarada";
import { CABECERA, EXCLUSIONES, FUENTES, META, SECCIONES } from "./_lib/copy";

/**
 * `/cobertura` — qué entra en el producto, con qué alcance, y qué queda fuera.
 *
 * La página tenía tres bloques de prosa que nombraban PLACSP, TED, Galicia y
 * Euskadi a mano cuando el repositorio ya registraba siete fuentes. Nada
 * fallaba: una declaración de cobertura escrita a mano no se entera de que el
 * código cambió. Desde T7 (D16, 2026-09-06) el inventario y las exclusiones
 * salen de `GET /api/v1/publico/cobertura`; lo que queda aquí escrito son las
 * reglas de entrada, que no viven en ninguna tabla.
 */

export const metadata: Metadata = metadatosPublicos({
  titulo: META.title,
  descripcion: META.description,
  ruta: "/cobertura",
});

/**
 * Una hora, como el resto de la superficie pública. La cobertura declarada
 * cambia con un despliegue, no con una ingesta, así que revalidar más a menudo
 * solo gastaría regeneraciones.
 */
export const revalidate = 3600;

const FAMILIAS = "Familias observadas";

export default function CoberturaPage() {
  return (
    <PaginaEvidencia
      titulo={CABECERA.titulo}
      introduccion={CABECERA.introduccion}
      secciones={SECCIONES}
      masSecciones={[FUENTES.titulo, EXCLUSIONES.titulo, FAMILIAS]}
    >
      <CoberturaDeclarada />
      <SeccionPartida
        titulo={FAMILIAS}
        entrada={
          <div className="flex flex-col gap-3">
            <EnlaceIrPublico href="/licitaciones">Explorar por comunidad autónoma</EnlaceIrPublico>
            <EnlaceIrPublico href="/cpv">Explorar por código CPV</EnlaceIrPublico>
          </div>
        }
      >
        <MuroFamilias />
      </SeccionPartida>
    </PaginaEvidencia>
  );
}
