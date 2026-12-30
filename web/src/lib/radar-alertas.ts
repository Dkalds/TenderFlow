/** Parámetro del Radar con «De mis alertas» puesto; lo escribe también el correo (`services/email_digest.py`). */
export const PARAMETRO_ALERTAS = "alertas";

/** La bandeja donde se revisa lo que encuentran las reglas, venga de donde venga el aviso. */
export const RUTA_RADAR_ALERTAS = `/radar?${PARAMETRO_ALERTAS}=1`;
