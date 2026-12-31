import { EspacioMarcoEsqueleto, VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";

/** Esqueleto de ruta de Mi perfil: el mismo que pinta la página mientras llega el perfil. */
export default function MiPerfilLoading() {
  return (
    <EspacioMarcoEsqueleto spaceKey="mi-perfil">
      <VistaMarcoEsqueleto />
    </EspacioMarcoEsqueleto>
  );
}
