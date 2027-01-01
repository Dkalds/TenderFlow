import type { Metadata } from "next";
import Link from "next/link";
import { EventoSolicitud } from "@/app/(publico)/_components/evento-solicitud";
import { CTA_PRIMARIO, CTA_SECUNDARIO, TITULO_PAGINA } from "@/app/(publico)/_components/piel-publica";
import { ANCLA_SOLICITUD } from "@/lib/contacto";
import { cn } from "@/lib/utils";

/**
 * Destino del 303 con el que responde `POST /publico/solicitudes-acceso`.
 *
 * Que sea una página y no un JSON es lo que permite que el formulario funcione
 * sin JavaScript: el navegador sigue la redirección y el visitante ve una
 * confirmación normal.
 *
 * `noindex` porque no es contenido: es el acuse de recibo de una acción, y
 * Google no tiene nada que hacer aquí. Se sirve igualmente sin sesión, así que
 * su prefijo entra en el control de rutas públicas del proxy.
 *
 * El `estado` distingue **qué** falló, y no solo que algo falló. Con un único
 * `?estado=error` esta página tenía que decir "revisa el email y la casilla"
 * aunque la API supiera perfectamente cuál de los dos era: quien se equivoca en
 * un formulario que ya ha perdido lo escrito y encima no sabe en qué se
 * equivocó, no lo reescribe. Lo que no vuelve son los datos: el email es un
 * dato personal y no viaja en una query string (ver el módulo de la ruta).
 *
 * Alineada a la izquierda y sin icono: el titular ya dice si salió bien o qué
 * falló.
 */
export const metadata: Metadata = {
  title: "Solicitud recibida",
  robots: { index: false, follow: false },
};

/**
 * Mensaje por estado. Las claves son las que emite la API
 * (`ESTADO_*` en `api/routes/publico_solicitudes.py`); cualquier otra cosa —una
 * URL escrita a mano, un estado nuevo sin desplegar aquí— cae en el genérico,
 * que sigue siendo un mensaje útil y no una página rota.
 */
const FALLOS: Record<string, { titulo: string; texto: string }> = {
  email: {
    titulo: "Ese email no parece válido",
    texto:
      "Vuelve al formulario y revisa la dirección. El resto de lo que escribiste no se ha guardado: por seguridad no viaja en la URL, así que hay que ponerlo otra vez.",
  },
  consentimiento: {
    titulo: "Falta aceptar el tratamiento de los datos",
    texto:
      "Sin esa casilla marcada no hay base legal para guardar tu dirección, así que la solicitud no se registra. Está justo encima del botón de enviar.",
  },
  limite: {
    titulo: "Demasiados envíos desde tu conexión",
    texto:
      "El formulario admite unos pocos envíos por minuto y por conexión —en una oficina la comparte todo el mundo—. Espera un minuto y vuelve a intentarlo; no se ha perdido nada.",
  },
  error: {
    titulo: "No hemos podido registrar la solicitud",
    texto: "Ha fallado por nuestro lado o el envío llegó incompleto. Vuelve al formulario e inténtalo otra vez.",
  },
};

export default async function SolicitudRecibida({ searchParams }: { searchParams: Promise<{ estado?: string }> }) {
  const { estado } = await searchParams;
  const fallo = estado ? (FALLOS[estado] ?? FALLOS.error) : null;

  return (
    <section className="mx-auto w-full max-w-6xl px-6 py-20 md:py-28">
      {/* Único punto del embudo que sabe si el POST prosperó. */}
      <EventoSolicitud estado={fallo ? (estado ?? "error") : "ok"} />

      {/* Que no se envió va dicho aparte: el titular del fallo dice la causa, no la consecuencia. */}
      <h1 className={cn(TITULO_PAGINA, "max-w-[20ch]")}>{fallo ? fallo.titulo : "Solicitud recibida"}</h1>
      {fallo && <p className="text-destructive mt-4 text-base font-medium">Solicitud no enviada</p>}
      <p className="text-muted-foreground mt-5 max-w-[58ch] text-lg leading-relaxed text-pretty">
        {fallo
          ? fallo.texto
          : "Si la pediste con un correo de empresa, lo normal es que en breve te llegue a ese buzón el enlace para crear tu cuenta. Con un correo personal la revisa una persona, y tarda más."}
      </p>
      <Link href={fallo ? `/#${ANCLA_SOLICITUD}` : "/"} className={cn(fallo ? CTA_PRIMARIO : CTA_SECUNDARIO, "mt-9")}>
        {fallo ? "Volver al formulario" : "Volver a la portada"}
      </Link>
    </section>
  );
}
