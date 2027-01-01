# Runbook: Rate Limit Reset

**Propósito**: levantar un límite de tasa del login o de la API antes de que caduque.
**Cuándo**: alguien recibe 429 sin motivo, o `login_cuenta_en_pausa` en los logs.

Todos los límites caducan solos: 60 s los de la API, 5 min los de login por IP y
correo, 1 h los de login por cuenta. El de login por cuenta se renueva con cada fallo:
mientras alguien siga probando contraseñas, no caduca. Si el 429 afecta a mucha gente a la vez, borrar
filas no lo arregla: mirá antes [ip-del-cliente.md](ip-del-cliente.md).

## Ver los límites activos

```bash
python - <<'EOF'
import time

from db.database import connect_read

with connect_read() as c:
    for key, hits in c.execute(
        "SELECT key, COUNT(*) FROM rate_limits WHERE ts >= %s GROUP BY key ORDER BY 2 DESC LIMIT 50",
        (time.time() - 3600,),
    ).fetchall():
        print(hits, key)
EOF
```

## Levantar uno

El de login por cuenta, y el de los códigos de la verificación en dos pasos, se quitan
desde la ficha de la persona: `/ops` › Accesos y claves › Usuarios › «Ver ficha» ›
«Quitar el bloqueo». El de login por cuenta lo quita también la propia persona al
restablecer su contraseña. El de IP y correo no se puede quitar desde ahí: se espera, o
se borra su clave como abajo.

Las claves son `<cubo>:<hash>`. El login usa dos cubos: `login_fail` (IP y correo) y
`login_fail_cuenta` (solo el correo; pasados 20 fallos exige una pausa de hasta 2 min
entre intentos, `api/routes/auth/login.py::_pausa_por_cuenta`). El hash del segundo
son los 32 primeros caracteres del sha256 del correo en minúsculas.

La pausa por cuenta no se aplica en la red desde la que esa persona ya abrió sesión, hasta
30 días después de que esa sesión se cierre o caduque. Si
le sale el 429, o entra desde una red nueva o ella (o alguien de su misma red) falló 5
veces en 5 minutos.

```bash
python -c "from db.rate_limits import clear_login_attempts as c; c('<hash>', bucket='login_fail_cuenta')"
```

No se vacía la tabla entera: quitaría también el freno a un ataque en curso.

## Cambiar los límites de la API

`API_RATE_LIMIT_MAX_CALLS` (120) y `API_RATE_LIMIT_WINDOW_SECONDS` (60). En producción
se cambian en Render, y **guardar una variable allí vuelve a desplegar la API**.
