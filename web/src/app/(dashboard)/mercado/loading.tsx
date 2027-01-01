import { EspacioMarcoEsqueleto } from "@/components/layout/marco-esqueleto";
import { CargandoMercado } from "./_components/estados";

/** Esqueleto de ruta de Mercado: la cabecera con sus pestañas y el mismo cuerpo que espera a los datos. */
export default function MercadoLoading() {
  return (
    <EspacioMarcoEsqueleto spaceKey="mercado">
      <CargandoMercado />
    </EspacioMarcoEsqueleto>
  );
}
