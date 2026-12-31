import { EspacioMarcoEsqueleto, VistaMarcoEsqueleto } from "@/components/layout/marco-esqueleto";

/**
 * Esqueleto de ruta de Equipo. Cuatro pestañas, las que ve cualquiera:
 * «Conexiones» depende del rol, que aquí todavía no se sabe.
 */
export default function EquipoLoading() {
  return (
    <EspacioMarcoEsqueleto spaceKey="equipo" pestanas={4}>
      <VistaMarcoEsqueleto />
    </EspacioMarcoEsqueleto>
  );
}
