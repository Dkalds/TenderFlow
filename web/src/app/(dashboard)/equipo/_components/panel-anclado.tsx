import { Panel, PanelTitle, type TonoPanel } from "@/components/console/panel";

/**
 * Un ajuste de «Organización»: panel con título al que se enlaza por su `id`
 * (`/equipo?tab=organizacion#capacidad`). Es enfocable porque el salto deja ahí
 * el foco (`lib/llevar-a.ts`).
 */
export function PanelAnclado({
  id,
  title,
  tono,
  children,
}: {
  id: string;
  title: string;
  tono?: TonoPanel;
  children: React.ReactNode;
}) {
  return (
    <Panel id={id} tono={tono} role="group" aria-labelledby={`${id}-titulo`} tabIndex={-1}>
      <PanelTitle id={`${id}-titulo`} title={title} />
      {children}
    </Panel>
  );
}
