"use client";

/**
 * Activa la cuenta con el enlace del correo: se elige la contraseña y se entra.
 *
 * Al montar lee el token del fragmento (`#token=…`, que no viaja al servidor
 * ni a los logs de acceso), lo quita de la URL y enseña el formulario. El token
 * se canjea al enviarlo, junto con la contraseña, en `POST /auth/verify-email`:
 * la que se escribió en el alta no vale, porque cualquiera pudo darse de alta
 * con el correo de otro. Con 200 la API ya dejó la cookie de sesión, y se entra
 * con navegación dura en `/resumen`, como al final del login: el
 * `SessionProvider` tiene que arrancar con la sesión nueva.
 *
 * El token es de **un solo uso**, pero solo lo gasta el éxito: tras una
 * contraseña rechazada, la cuota de intentos o un fallo de red, el formulario
 * sigue ahí con lo escrito y el mismo token.
 *
 * Misma carcasa (`Puerta`), campos, aviso de error y forma de quitar el
 * fragmento que `/restablecer-contrasena`, que es el otro destino de un enlace
 * del correo.
 */

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Puerta } from "@/app/(publico)/_components/puerta";
import { CamposContrasenaNueva, NO_COINCIDEN } from "@/app/login/_components/campos-contrasena-nueva";
import { Aviso } from "@/components/console/aviso";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { registrarEvento } from "@/lib/analytics";
import { solicitarAccesoHref } from "@/lib/contacto";
// Del store y no de `hooks/use-organization`, que arrastraría todos sus hooks.
import { olvidarOrganizacionPorDefecto } from "@/lib/organization-store";
import { getErrorMessage } from "@/lib/query-feedback";
import { useVerificarCorreo } from "../_hooks/use-verificar-correo";

/** `detail` del 403 de `/auth/verify-email`: se revocó el acceso tras el alta. */
const SIN_ACCESO = "access_not_granted";

/** Adónde se entra al activar la cuenta. */
const DESTINO = "/resumen";

/** Donde se pide otro enlace: el alta con el mismo correo lo manda. */
const OTRO_ENLACE = "/login?modo=registro";

type Estado =
  | { fase: "leyendo" }
  | { fase: "formulario"; token: string }
  | { fase: "activada" }
  | { fase: "sin_token" }
  | { fase: "caducado" }
  | { fase: "sin_acceso" };

/** Navegación dura: el `SessionProvider` tiene que arrancar con la cookie nueva. */
function navegarDuro(ruta: string) {
  window.location.href = ruta;
}

/**
 * Quita el fragmento de la URL de forma que el router de Next se entere y no
 * lo reponga: `null` como estado y después de los efectos de montaje (el
 * porqué, en `restablecer-contrasena/page.tsx`).
 */
function quitarFragmento() {
  queueMicrotask(() => {
    const { pathname, search } = window.location;
    window.history.replaceState(null, "", pathname + search);
  });
}

function tokenDelFragmento(): string | null {
  return new URLSearchParams(window.location.hash.replace(/^#/, "")).get("token");
}

export function VerificacionCorreo({ irA = navegarDuro }: { irA?: (ruta: string) => void }) {
  const [estado, setEstado] = useState<Estado>({ fase: "leyendo" });
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const campo = useRef<HTMLInputElement>(null);
  const verificar = useVerificarCorreo();

  useEffect(() => {
    function leerFragmento() {
      const token = tokenDelFragmento();
      if (token) {
        setEstado({ fase: "formulario", token });
        setError(null);
        quitarFragmento();
      } else {
        // Un fragmento sin token no borra el que ya se leyó.
        setEstado((previo) => (previo.fase === "leyendo" ? { fase: "sin_token" } : previo));
      }
    }
    leerFragmento();
    // Pegar el enlace en esta misma pestaña solo cambia el fragmento.
    window.addEventListener("hashchange", leerFragmento);
    return () => window.removeEventListener("hashchange", leerFragmento);
  }, []);

  /** El fallo es de la contraseña: se dice y se vuelve al campo a corregirla. */
  function corregir(texto: string) {
    setError(texto);
    campo.current?.focus();
  }

  async function activar(event: FormEvent, token: string) {
    event.preventDefault();
    setError(null);
    if (password !== confirmation) return corregir(NO_COINCIDEN);
    try {
      await verificar.mutateAsync({ token, password });
    } catch (err) {
      const deLaApi = err instanceof ApiError ? err : null;
      if (deLaApi?.status === 400) return setEstado({ fase: "caducado" });
      if (deLaApi?.status === 403 && deLaApi.message === SIN_ACCESO) return setEstado({ fase: "sin_acceso" });
      const texto = getErrorMessage(err, "accion");
      // 422: fuera de la política. Lo demás (cuota, red, 5xx) no es de lo escrito.
      return deLaApi?.status === 422 ? corregir(texto) : setError(texto);
    }
    setEstado({ fase: "activada" });
    // Sesión nueva: la organización por defecto que recordaba este navegador
    // puede ser de otra persona (ver `olvidarOrganizacionPorDefecto`).
    olvidarOrganizacionPorDefecto();
    // Primera entrada de una cuenta del alta cerrada. Va antes de la
    // navegación dura y puede perderse si la analítica no había arrancado;
    // se acepta, como en el login.
    registrarEvento("sesion_iniciada", { metodo: "registro" });
    irA(DESTINO);
  }

  let panel: React.ReactNode;
  if (estado.fase === "leyendo") {
    panel = (
      <p role="status" className="text-muted-foreground text-sm">
        Leyendo el enlace…
      </p>
    );
  } else if (estado.fase === "formulario") {
    const { token } = estado;
    panel = (
      <form onSubmit={(event) => void activar(event, token)} className="space-y-4">
        {error && (
          <div id="verificar-error" className="animate-in fade-in-0 slide-in-from-bottom-2">
            <Aviso tone="danger">{error}</Aviso>
          </div>
        )}
        <CamposContrasenaNueva
          ref={campo}
          etiqueta="Contraseña"
          password={password}
          onPassword={setPassword}
          confirmation={confirmation}
          onConfirmation={setConfirmation}
          errorId={error ? "verificar-error" : undefined}
        />
        <Button type="submit" className="w-full" disabled={verificar.isPending}>
          {verificar.isPending ? "Activando…" : "Activar mi cuenta"}
        </Button>
      </form>
    );
  } else if (estado.fase === "activada") {
    panel = (
      <p role="status" className="text-sm">
        Cuenta activada. Entrando en TenderFlow…
      </p>
    );
  } else if (estado.fase === "caducado") {
    panel = (
      <div className="space-y-4">
        <Aviso tone="danger" title="El enlace no es válido o ha caducado">
          Cada enlace sirve una sola vez y caduca. Si tu cuenta ya está activa, inicia sesión; si no, vuelve a darte de
          alta con el mismo correo y te enviaremos otro.
        </Aviso>
        <Button asChild className="w-full">
          <Link href={OTRO_ENLACE}>Pedir otro enlace</Link>
        </Button>
        <Button asChild variant="ghost" className="w-full">
          <Link href="/login">Iniciar sesión</Link>
        </Button>
      </div>
    );
  } else if (estado.fase === "sin_acceso") {
    panel = (
      <div className="space-y-4">
        <Aviso tone="danger" title="Este correo ya no tiene acceso a TenderFlow">
          El acceso se retiró después de crear la cuenta, así que no se ha activado.
        </Aviso>
        <Button asChild className="w-full">
          <a href={solicitarAccesoHref()}>Solicita acceso</a>
        </Button>
      </div>
    );
  } else {
    panel = (
      <div className="space-y-4">
        <Aviso tone="warning" title="Falta el código del enlace">
          Abre otra vez el enlace desde el correo, sin recortarlo. Si no lo encuentras, vuelve a darte de alta con el
          mismo correo y te enviaremos otro.
        </Aviso>
        <Button asChild className="w-full">
          <Link href={OTRO_ENLACE}>Pedir otro enlace</Link>
        </Button>
      </div>
    );
  }

  // La salida al login, salvo donde el panel ya la lleva o ya se está entrando.
  const conSalida = estado.fase === "formulario" || estado.fase === "sin_token" || estado.fase === "sin_acceso";

  return (
    <Puerta
      titulo="Activa tu cuenta"
      lede={
        estado.fase === "formulario"
          ? "Elige tu contraseña y entra. Te la pedimos aquí porque solo quien recibe el correo puede elegirla; puede ser la misma que escribiste al darte de alta."
          : "Con el enlace que te enviamos al correo."
      }
      panel={panel}
    >
      {conSalida && (
        <Link
          href="/login"
          className="text-muted-foreground hover:text-foreground focus-visible:ring-ring -my-1.5 inline-flex items-center gap-2 rounded-sm py-1.5 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          Volver a iniciar sesión
        </Link>
      )}
    </Puerta>
  );
}
