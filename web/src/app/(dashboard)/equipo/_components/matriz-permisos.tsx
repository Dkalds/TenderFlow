/**
 * Qué puede hacer cada rol, como una escalera: cada uno puede lo suyo y todo lo
 * del anterior. Responde lo que se pregunta quien invita a alguien: a qué le
 * está dando acceso.
 *
 * Es documentación de la política que aplica el backend, no la política: lo que
 * manda son sus comprobaciones de permisos.
 */

import { Panel, PanelTitle } from "@/components/console/panel";
import { ROLE_LABELS } from "../_lib/etiquetas";

const ESCALONES: { rol: keyof typeof ROLE_LABELS; puede: { que: string; donde: string }[] }[] = [
  {
    rol: "viewer",
    puede: [{ que: "Ver los espacios de análisis", donde: "Radar, Mercado, Competencia" }],
  },
  {
    rol: "member",
    puede: [
      { que: "Guardar vistas y reglas propias", donde: "Mi Watchlist, Mi perfil" },
      { que: "Abrir y editar oportunidades", donde: "Decisión, responsable, precio" },
    ],
  },
  {
    rol: "admin",
    puede: [
      { que: "Declarar NIF y capacidad", donde: "Pestaña Organización" },
      { que: "Invitar y quitar miembros", donde: "Y cambiar su rol, salvo el de otro administrador" },
      { que: "Claves de API, webhooks e integraciones", donde: "Pestaña Integraciones" },
      { que: "Ver Dirección", donde: "Resultados, carga y actividad del equipo" },
    ],
  },
  {
    rol: "owner",
    puede: [
      { que: "Nombrar administradores y cambiar su rol", donde: "Pestaña Miembros" },
      { que: "Traspasar o borrar la organización", donde: "Pestaña Organización" },
    ],
  },
];

export function MatrizPermisos() {
  return (
    <Panel>
      <PanelTitle title="Qué puede hacer cada rol" as="h2" />
      <ol className="grid gap-x-8 gap-y-4 sm:grid-cols-2 xl:grid-cols-1">
        {ESCALONES.map(({ rol, puede }, indice) => (
          <li key={rol} className="border-divider border-t pt-3">
            <h3 className="text-tf-body font-semibold">{ROLE_LABELS[rol]}</h3>
            {indice > 0 && (
              <p className="text-tf-meta text-muted-foreground">
                Todo lo de {ROLE_LABELS[ESCALONES[indice - 1].rol].toLowerCase()}, y además:
              </p>
            )}
            <ul className="mt-1.5 space-y-1.5">
              {puede.map(({ que, donde }) => (
                <li key={que} className="text-tf-body">
                  {que}
                  <span className="text-tf-meta text-muted-foreground block">{donde}</span>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </Panel>
  );
}
