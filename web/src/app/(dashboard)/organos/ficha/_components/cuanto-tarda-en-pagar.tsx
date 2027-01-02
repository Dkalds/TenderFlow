import { Panel, PanelTitle } from "@/components/console/panel";
import { PagoAdministracion } from "@/components/pago-administracion";
import type { FichaOrgano } from "@/hooks/use-organos";

/** La cifra de Hacienda de cada administración del cliente. Sin ninguna, no hay panel. */
export function CuantoTardaEnPagar({ pagos }: { pagos: FichaOrgano["pagos"] }) {
  if (pagos.length === 0) return null;
  return (
    <section aria-labelledby="cuanto-tarda-en-pagar">
      <Panel className="text-tf-body">
        <PanelTitle as="h2" id="cuanto-tarda-en-pagar" title="Cuánto tarda en pagar" />
        <ul className="space-y-3">
          {pagos.map((pago) => (
            <li key={`${pago.administracion} ${pago.dias}`}>
              <PagoAdministracion pago={pago} />
            </li>
          ))}
        </ul>
      </Panel>
    </section>
  );
}
