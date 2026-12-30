"""Settings de observabilidad: logs, latido del healthcheck, Grafana y anomalías.

Módulo hermano de ``config/settings.py`` (P3 «Los dos módulos-dios»): ``Settings``
hereda de esta clase, así que los nombres de las variables de entorno y el
acceso (``settings.LOG_FORMAT``) son los de siempre.

Sin ``model_config`` propio, por lo mismo que ``config/settings_resumen.py``.
"""

from __future__ import annotations

from typing import Self

from pydantic import SecretStr, model_validator

from config.settings_entorno import EntornoSettings


class ObservabilidadSettings(EntornoSettings):
    """Formato de log, nivel de alerta, heartbeat, Grafana y anomalías."""

    # ── Observabilidad ───────────────────────────────────────────────────
    LOG_FORMAT: str = ""
    ALERT_MIN_LEVEL: str = "warn"
    # Dead-man's switch del healthcheck (scheduler/latido.py): URL que un
    # servicio externo espera recibir tras cada chequeo con alertas. Vacía →
    # no se hace ninguna petición. Es SecretStr porque quien la conoce puede
    # fingir el latido.
    HEALTHCHECK_HEARTBEAT_URL: SecretStr = SecretStr("")

    # ── Mantenimiento automático ─────────────────────────────────────────
    # Vigía de turnos (scheduler/vigia_turnos.py): la API relanza en Actions los
    # turnos que GitHub descarta. Entra como GitHub App (identificador y clave
    # privada), que no caduca; sin las dos, con el token personal, que sí. Ambos de
    # un solo repositorio, con Actions: Read and write y nada más. Sin ninguno el
    # vigía no arranca y queda el rescate horario. VIGIA_TURNOS_MINUTOS=0 lo apaga.
    VIGIA_TURNOS_APP_ID: str = ""
    VIGIA_TURNOS_APP_PRIVATE_KEY: SecretStr = SecretStr("")
    VIGIA_TURNOS_GITHUB_TOKEN: SecretStr = SecretStr("")
    VIGIA_TURNOS_REPO: str = "Dkalds/TenderFlow"
    VIGIA_TURNOS_MINUTOS: int = 12
    # Simulacro mensual (scripts/simulacro_restauracion.py): token de la Management
    # API de Supabase, para mirar si sus copias existen y son recientes. Opcional.
    SUPABASE_ACCESS_TOKEN: SecretStr = SecretStr("")
    # Informe mensual (scheduler/jobs/informe_mensual.py): cargos del equipo de
    # Vercel. Opcionales: sin ellos esa línea sale «sin medir».
    VERCEL_TOKEN: SecretStr = SecretStr("")
    VERCEL_TEAM_ID: str = ""
    # ── Custodia (scheduler/custodia.py, scheduler/jobs/secretos_edad.py) ─
    # Edad de los secretos: huella diaria por plano y aviso a los 80 y 90 días.
    SECRETOS_EDAD_ENABLED: bool = True
    # Verificación diaria de la cadena de auditoría y, si está íntegra, su purga
    # de retención. Apagarla detiene también la purga de `audit_log`.
    AUDITORIA_VERIFICACION_ENABLED: bool = True

    # ── Grafana ─────────────────────────────────────────────────────────
    GF_SECURITY_ADMIN_PASSWORD: SecretStr = SecretStr("")

    # ── Anomaly detection ────────────────────────────────────────────────
    # Activar detección de anomalías en el scheduler
    ANOMALY_ALERT_ENABLED: bool = True
    # Desviaciones estándar para considerar un importe anómalo vs. histórico del órgano
    ANOMALY_IMPORTE_SIGMA: float = 2.0
    # % de baja sobre el presupuesto a partir del cual se alerta (baja temeraria)
    ANOMALY_BAJA_THRESHOLD: float = 80.0
    # Factor vs. media diaria de los últimos 30d para considerar spike de publicaciones
    ANOMALY_SPIKE_FACTOR: float = 3.0

    @model_validator(mode="after")
    def _validate_prod_password_not_weak(self) -> Self:
        """En producción, rechazar contraseñas débiles conocidas.

        Aplica a todos los perfiles: cualquier proceso puede exponer Grafana.
        """
        if not self._is_prod_data:
            return self
        from config.password_policy import check_password_strength

        # Validar GF_SECURITY_ADMIN_PASSWORD
        gf_pw = self.GF_SECURITY_ADMIN_PASSWORD.get_secret_value()
        if gf_pw:
            result = check_password_strength(
                gf_pw,
                min_length=16,
                label="GF_SECURITY_ADMIN_PASSWORD",
            )
            if not result.is_strong:
                raise ValueError(
                    f"GF_SECURITY_ADMIN_PASSWORD es débil: {result.summary}. "
                    "Usa una contraseña de al menos 16 caracteres."
                )
        return self
