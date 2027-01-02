# Runbook: avisos en el móvil y el escritorio (Web Push)

**Propósito**: encender los avisos push, saber qué pasa si se cambia su clave y qué
mirar cuando no llegan.

**Responsable**: propietario (panel de Render).

---

## Cómo funciona

1. El despachador escribe la campana y, con ella, el texto que dirán los dispositivos
   (`user_notifications.push_titulo`; qué eventos lo llevan, en el campo `push` de
   `shared/events.py`). Solo si la persona tiene algún dispositivo.
2. Después encola `avisos_push`. De noche, para las 6:00; si la cola llega tarde y ya es de
   noche, también espera.
3. La API lo ejecuta (`services/avisos_push.py`): junta lo pendiente de cada persona en
   un solo aviso, lo cifra para cada navegador (RFC 8291) y lo manda a su servicio push
   (Google, Mozilla, Apple o Microsoft), que no puede leerlo.

La pantalla bloqueada la ve cualquiera: el aviso dice qué hay, nunca de qué expediente,
por cuánto ni de qué organización.

El ritmo es el del correo. En pausa solo suenan los plazos que nadie releva. Las reglas
diarias suenan una vez al día y las semanales, solo por lo que cierra en una semana.

## Encenderlos

Sin la clave, Mi perfil › Avisos no ofrece nada y la API no intenta enviar.

```bash
openssl rand -base64 32 | tr '+/' '-_' | tr -d '='
```

Son 43 caracteres. Ponlos en Render, servicio `TenderFlow` (la API) → *Environment*, como
`VAPID_PRIVATE_KEY`, y guarda una copia en el gestor de contraseñas. No van en GitHub
Actions ni en Vercel: la pública se calcula de ella y la web la pide a la API. Con una
clave a medio copiar la API no arranca y lo dice.

Para comprobarlo: Mi perfil › Avisos › «En este dispositivo» → Activar → «Enviar una
de prueba».

## Cambiar la clave

No hace falta hacerlo por calendario. Los dispositivos activados con la anterior dejan
de recibir hasta que su dueño vuelve a abrir la web, que los activa sola con la nueva.

Para apagar los avisos de todos, vacía la variable: los dispositivos se quedan guardados.

## No llegan

| En los logs de la API | Qué es |
| --- | --- |
| `avisos_push_rechazado` con `estado` 401 o 403 | La clave no es la que usó ese navegador. Se arregla al abrir la web |
| `avisos_push_rechazado` con 429 o 5xx | El servicio push va mal. La cola lo repite, hasta un día |
| `avisos_push_dispositivo_caducado` | El navegador ya no existe o su dueño quitó el permiso. Se borra solo |
| `avisos_push_sin_respuesta` con `error` `ResolucionRechazada` | No se resolvió el nombre del servicio, así que no salió nada. La cola lo repite, hasta un día |
| `avisos_push_sin_respuesta` con otro `error` | No contestó. No se repite, porque pudo llegar; sigue en la campana |
| `avisos_push_sin_encolar` | La cola no respondió. Lo recoge la pasada siguiente |
| Nada | Mira si la persona tiene dispositivos y si el trabajo `avisos_push` está en `jobs` |

En el dispositivo: el permiso del navegador, el modo no molestar del sistema y, en iPhone
o iPad, que la web esté añadida a la pantalla de inicio (iOS 16.4 o posterior).

## Límites

- Un dispositivo es una sesión. Cerrarla, aquí o desde Mi cuenta, lo da de baja. Hay
  diez por persona.
- Que la sesión caduque no lo da de baja: recibe hasta 30 días más, para que no deje de
  avisar justo a quien entra poco. Mientras tanto sale en Mi cuenta, donde se cierra.
  Cambiar la contraseña los quita todos menos el de quien la cambia.
- Un servicio push que no esté en `HOSTS` (`shared/web_push.py`) se rechaza: la API
  llama a la dirección que le da el navegador.
