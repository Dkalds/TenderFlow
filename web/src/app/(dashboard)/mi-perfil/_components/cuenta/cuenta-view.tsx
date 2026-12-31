"use client";

/**
 * Mi cuenta — quién eres, cómo entras, qué más entra y qué hacer con tus datos.
 * Arriba, lo único que falta para que la cuenta esté bien cerrada.
 */

import { useEffect } from "react";
import { PanelError } from "@/components/console/panel";
import { FraseBanda } from "@/components/layout/banda";
import { MARCO } from "@/components/layout/marco";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useMiCuenta, useSesiones } from "@/hooks/use-ajustes";
import { useSession } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { type Alta, useAlta } from "../../_hooks/use-segundo-factor";
import { fraseDeCuenta } from "../../_lib/cuenta";
import { ANCLA_SEGUNDO_PASO, ComoEntras } from "./como-entras";
import { Conexiones } from "./conexiones";
import { SesionesCard } from "./sesiones-card";
import { Tu } from "./tu";
import { TusDatos } from "./tus-datos";

const irA = (id: string) => document.getElementById(id)?.scrollIntoView?.({ block: "start" });

function Cabecera({ sinContrasena, alta }: { sinContrasena: boolean; alta: Alta }) {
  const segundoPaso = useSession().user?.mfa_required === true;
  const sesiones = useSesiones();
  return (
    <div className={cn(MARCO, "relative overflow-hidden px-4 pt-5 pb-16 md:px-7")}>
      <FraseBanda {...fraseDeCuenta(segundoPaso, sesiones.data?.items)} />
      {!segundoPaso && (
        <>
          <p className="text-tf-body text-rail-foreground mt-3 max-w-[62ch] text-pretty">
            {sinContrasena
              ? "Con él, para entrar hará falta también tu móvil."
              : "Con él, tu contraseña sola no abre la cuenta."}{" "}
            Se tarda un minuto.
          </p>
          {!alta.uri && (
            <Button
              className="mt-4"
              disabled={alta.pendiente}
              onClick={() => {
                alta.empezar();
                irA(ANCLA_SEGUNDO_PASO);
              }}
            >
              Activarlo
            </Button>
          )}
        </>
      )}
      <svg
        viewBox="0 0 1000 60"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-11 w-full"
      >
        <path className="fill-rio-2" d={`${OLAS}V60H0Z`} />
        <path className="stroke-orilla fill-none" strokeWidth={3} vectorEffect="non-scaling-stroke" d={OLAS} />
      </svg>
    </div>
  );
}

const OLAS = "M0 20Q60 6 120 20T240 20T360 20T480 20T600 20T720 20T840 20T960 20T1080 20";

export default function CuentaView({ ancla }: { ancla?: string }) {
  const cuenta = useMiCuenta();
  const sesion = useSession();
  const alta = useAlta();
  const cargando = cuenta.isPending || sesion.isLoading;

  useEffect(() => {
    if (ancla && !cargando) irA(ancla);
  }, [ancla, cargando]);

  return (
    <div className="h-full overflow-y-auto">
      {cargando ? (
        <div className={cn(MARCO, "space-y-3 px-4 pt-5 pb-16 md:px-7")}>
          <Skeleton className="h-9 w-72 max-w-full rounded-md" />
          <Skeleton className="h-9 w-64 max-w-full rounded-md" />
        </div>
      ) : (
        <Cabecera sinContrasena={cuenta.data?.has_password === false} alta={alta} />
      )}
      <div className="grid items-start gap-4 px-4 py-4 md:px-6 lg:grid-cols-2 xl:grid-cols-3">
        {cargando ? (
          [0, 1, 2].map((i) => <Skeleton key={i} className="h-72 w-full rounded-xl" />)
        ) : (
          <>
            <div className="min-w-0 space-y-4">
              {cuenta.data ? (
                <Tu cuenta={cuenta.data} />
              ) : (
                <PanelError
                  title="No se pudo cargar tu cuenta"
                  error={cuenta.error}
                  onRetry={() => void cuenta.refetch()}
                />
              )}
            </div>
            <div className="min-w-0 space-y-4">
              <ComoEntras cuenta={cuenta.data} alta={alta} />
              <SesionesCard />
            </div>
            <div className="min-w-0 space-y-4 lg:max-xl:col-span-2">
              <Conexiones />
              <TusDatos />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
