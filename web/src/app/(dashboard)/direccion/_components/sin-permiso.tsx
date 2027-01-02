/**
 * Lo que ve quien no es propietario ni administrador. El permiso lo decide el
 * backend (403 en `/pursuits/direccion` y `/pursuits/direccion/carga`); esto
 * sólo lo dice, en todas las vistas del espacio con la misma frase.
 */
import Link from "next/link";
import { Panel, PanelEmpty } from "@/components/console/panel";
import { Button } from "@/components/ui/button";
import { ICONO_ADMIN } from "@/lib/iconos";

export function SinPermisoDireccion() {
  return (
    <Panel>
      <PanelEmpty
        icon={ICONO_ADMIN}
        title="Dirección es solo para propietarios y administradores"
        hint="Tu rol en esta organización no permite ver este espacio. Si lo necesitas, pide a un propietario que te haga administrador."
        action={
          <Button asChild variant="outline">
            <Link href="/equipo">Ver quién es propietario</Link>
          </Button>
        }
      />
    </Panel>
  );
}
