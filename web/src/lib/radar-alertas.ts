/** Parámetro del Radar con «De mis alertas» puesto; lo escribe también el correo (`services/email_digest.py`). */
export const PARAMETRO_ALERTAS = "alertas";

/** La bandeja donde se revisa lo que encuentran las reglas, venga de donde venga el aviso. */
export const RUTA_RADAR_ALERTAS = `/radar?${PARAMETRO_ALERTAS}=1`;

/** Lo que se pospone una señal fuera del Radar, donde no se elige el plazo: una semana de trabajo. */
export const DIAS_POSPONER = 7;

/** Parámetro del Radar con «Para ti» puesto; lo escribe también el correo (`services/email_digest.py`). */
export const PARAMETRO_PARA_TI = "para_ti";

/** El Radar solo con lo que encaja con «Qué busco» de Mi perfil. */
export const RUTA_RADAR_PARA_TI = `/radar?${PARAMETRO_PARA_TI}=1`;
