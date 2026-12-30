/**
 * Lo que se viene a hacer en la puerta: `/login`, `/restablecer-contrasena`,
 * `/verificar-correo` y el 404 raíz. Titular, una línea de entrada y el
 * formulario, centrados en la mitad clara de la pantalla; la otra mitad —la
 * marca y su fondo— la pone `MarcoPuerta`.
 *
 * El formulario va sin caja: la mitad entera ya es su panel.
 *
 * Una sola animación de entrada, la del panel (200 ms): es una pantalla que se
 * ve una vez por sesión. El orden de tabulación es el visual: logo, pausa del
 * fondo, panel y lo que cuelga debajo.
 *
 * Sin `"use client"`: la monta tanto el 404 raíz (servidor) como el login
 * (cliente). `main#main-content` con `tabIndex={-1}` es el destino del enlace
 * de salto del layout raíz, como en el resto de la aplicación.
 */
export function Puerta({
  titulo,
  lede,
  children,
  panel,
}: {
  titulo: string;
  /** Una línea bajo el titular. */
  lede?: React.ReactNode;
  /** Lo que cuelga debajo: enlaces de salida, destinos. */
  children?: React.ReactNode;
  /** El formulario. */
  panel?: React.ReactNode;
}) {
  return (
    <main
      id="main-content"
      tabIndex={-1}
      className="bg-card flex flex-1 flex-col px-6 py-10 focus:outline-none sm:py-16 lg:justify-center"
    >
      <div className="mx-auto w-full max-w-[26rem]">
        <h1 className="font-display text-tf-hero text-balance">{titulo}</h1>
        {lede != null && <p className="text-tf-lede text-muted-foreground mt-3 font-normal text-pretty">{lede}</p>}
        {panel != null && (
          <div className="animate-in fade-in-0 slide-in-from-bottom-2 anim-duration-200 mt-8">{panel}</div>
        )}
        {children ? <div className="mt-8">{children}</div> : null}
      </div>
    </main>
  );
}
