"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useTheme } from "next-themes";
import { AlignJustify, Check, LayoutGrid, LogOut, Moon, Sun } from "lucide-react";
import { ROLE_LABELS } from "@/app/(dashboard)/equipo/_lib/etiquetas";
import { type MontajeDiferido, useMontajeDiferido } from "@/components/ui/carga-diferida";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { DisparadorCuenta } from "@/components/layout/menus-diferidos";
import { useActiveOrganizationId, useOrganizations, useOrganizationStore } from "@/hooks/use-organization";
import { quienActivoPush, quitarPush } from "@/lib/avisos-push";
import { useDensity } from "@/lib/density";
import { ICONO_ESPACIO } from "@/lib/iconos";
import { cerrarSesion } from "@/lib/reautenticacion";

const PushAlDia = dynamic(() => import("@/components/push-al-dia").then((modulo) => modulo.PushAlDia), { ssr: false });

const IconoEquipo = ICONO_ESPACIO.equipo;

/**
 * Menú de cuenta del rail: lo que vivía en el extremo derecho del TopNav.
 * El rail lo monta diferido (`menus-diferidos.tsx`).
 */
export function MenuCuenta(montaje: MontajeDiferido) {
  // `resolvedTheme`, no `theme`: con `defaultTheme="system"` el valor de
  // `theme` es "system" hasta que el usuario elige, y este toggle decide el
  // siguiente tema a partir del que se está viendo de verdad.
  const { resolvedTheme, setTheme } = useTheme();
  const { compact, toggleCompact } = useDensity();
  const { disparador, abiertoAlMontar } = useMontajeDiferido(montaje);
  const organizaciones = useOrganizations().data;
  const activa = useActiveOrganizationId();
  const activar = useOrganizationStore((state) => state.setActiveOrganizationId);

  const handleLogout = async () => {
    // La API da de baja el dispositivo con la sesión; aquí también, por si esa petición falla.
    quitarPush().catch(() => undefined);
    await cerrarSesion("ConsoleRail.logout");
    // Recarga completa a propósito: tira la caché de React Query de la sesión
    // que se cierra y el `SessionProvider` arranca sin cookie.
    window.location.href = "/login";
  };

  return (
    <DropdownMenu defaultOpen={abiertoAlMontar}>
      <DropdownMenuTrigger asChild>
        <DisparadorCuenta ref={disparador} />
      </DropdownMenuTrigger>
      <DropdownMenuContent side="right" align="end" className="w-60">
        {organizaciones?.length ? (
          <>
            <p aria-hidden="true" className="text-tf-micro text-muted-foreground px-2 pt-1 pb-1.5 font-medium">
              Organización activa
            </p>
            {/* Opciones del menú y no un `Select`, que aquí dentro no llega al teclado ni al lector de pantalla. */}
            <div role="group" aria-label="Organización activa">
              {organizaciones.map(({ id, name, role }) => (
                <DropdownMenuItem
                  key={id}
                  role="menuitemradio"
                  aria-checked={id === activa}
                  className="justify-between"
                  onSelect={() => activar(id)}
                >
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{name}</span>{" "}
                    <span className="text-tf-micro text-muted-foreground block">{ROLE_LABELS[role]}</span>
                  </span>
                  {id === activa && <Check aria-hidden="true" />}
                </DropdownMenuItem>
              ))}
            </div>
            <DropdownMenuSeparator />
          </>
        ) : null}
        <DropdownMenuItem asChild>
          <Link href="/equipo">
            <IconoEquipo className="h-4 w-4" aria-hidden="true" />
            Gestionar equipo
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem
          onSelect={(event) => {
            event.preventDefault();
            toggleCompact();
          }}
        >
          {compact ? (
            <LayoutGrid className="h-4 w-4" aria-hidden="true" />
          ) : (
            <AlignJustify className="h-4 w-4" aria-hidden="true" />
          )}
          {compact ? "Densidad cómoda" : "Densidad compacta"}
        </DropdownMenuItem>
        <DropdownMenuItem
          onSelect={(event) => {
            event.preventDefault();
            setTheme(resolvedTheme === "dark" ? "light" : "dark");
          }}
        >
          {resolvedTheme === "dark" ? (
            <Sun className="h-4 w-4" aria-hidden="true" />
          ) : (
            <Moon className="h-4 w-4" aria-hidden="true" />
          )}
          {resolvedTheme === "dark" ? "Modo claro" : "Modo oscuro"}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => handleLogout()} className="text-destructive focus:text-destructive">
          <LogOut className="h-4 w-4" aria-hidden="true" />
          Cerrar sesión
        </DropdownMenuItem>
      </DropdownMenuContent>
      {/* Aquí porque llega a todas las pantallas sin contar en su First Load. */}
      {quienActivoPush() && <PushAlDia />}
    </DropdownMenu>
  );
}
