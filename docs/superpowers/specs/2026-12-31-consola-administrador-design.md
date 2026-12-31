# La consola del administrador contesta sola — diseño (2026-12-31)

- **Estado:** aprobado por el propietario el 2026-12-31 («implementa todos los puntos
  que mencionas»), sobre la lista de preguntas, acciones y fallos que siguen.

## Intención

Quien administra la plataforma abre `/ops` y sabe qué está roto, si ha entrado el dato,
cómo van los clientes y qué le espera, sin abrir GitHub, Render, Supabase, el correo ni
una terminal. Importa la función; el aspecto sigue el de la consola.

**Fracaso aunque funcione:** una pantalla en verde porque nadie midió. Lo que no se ha
medido se dice («sin dato», «aún no ha corrido») y nunca se pinta como cero.

## Qué contesta y dónde

| Pregunta | Vista | API |
| --- | --- | --- |
| Qué está roto, desde cuándo y qué hago | Hoy | `GET /admin/avisos` |
| ¿Ha entrado el dato de hoy? | Hoy | `GET /admin/altas` |
| ¿Salen los correos? | Hoy | `GET /admin/correos` |
| Qué espera una decisión mía | Hoy | las colas que ya existen |
| Errores de la API y del navegador | Hoy | `GET /security/client-errors` (con `origen`) |
| Cuánto ocupa la base y qué crece | Hoy | `GET /admin/base-datos` |
| Quién usa el producto y quién se va | Clientes | `GET /admin/organizaciones` |
| Quién es, qué tiene y por qué no entra | Clientes, Accesos | `GET /admin/users/{id}` (se amplía) |
| Por qué no le avisasteis de esta licitación | ficha del usuario | `GET /admin/users/{id}/aviso` |
| Tareas automáticas y versión publicada | Ejecuciones | `GET /admin/tareas` |
| Pliegos: descargados, leídos, con ficha | Ejecuciones | `GET /admin/pliegos` |
| IA gastada, tope y modelos | Ejecuciones | `GET /admin/ia` |
| Qué sabe el sistema de un expediente | Datos | `GET /admin/expedientes/{id}` |

La vista «Estado» pasa a llamarse «Hoy»; su `?vista=observabilidad` no cambia. «Clientes»
es la única vista nueva. El resto amplía las que hay.

**Acciones:** dar acceso sin solicitud y reenviar el aviso; mandar el enlace de contraseña,
cerrar las sesiones, quitar el bloqueo por intentos y quitar la verificación en dos pasos;
lanzar una tarea automática de una lista cerrada; apagar la IA; mandar a releer la ficha de
un pliego. Todas se confirman y dicen si salieron, y todas se auditan menos la de releer un
pliego, que usa la ruta de cualquier usuario.

**Fallos que se arreglan de paso**

1. La web dice «Invitación enviada por correo» aunque el correo no salga.
2. Invitar a alguien no le da acceso y nadie se entera: la consola lista a los invitados
   sin acceso y se les concede ahí. Concederlo solo es una decisión de seguridad y va como
   propuesta en un RFC.
3. `mantenimiento-mensual.yml` no pasa `REDIS_PASSWORD`: el informe del 2 de enero saldría
   sin el gasto de IA.
4. La tira dice «9 de 10 fuentes» porque cuenta como averiada una que está apagada.
5. Los pasos de resúmenes, avisos e informes salen en verde aunque fallen todos los envíos.

## Decisiones

- **De dónde sale el dato.** Se lee lo que ya se guarda. Sin migraciones:
  `registros_mantenimiento` acepta tipos nuevos (último chequeo, tamaño de la base) y
  `ops_events`, eventos nuevos (aviso enviado, correo fallido), con su purga de 30 días.
- **El chequeo no se ejecuta desde la API.** Lo guardan los que ya lo corren; la pantalla
  dice de cuándo es, y si es viejo, ese es el aviso.
- **Qué es «normal» en una fuente:** la mediana del mismo día de la semana en las cuatro
  anteriores, y solo donde el volumen la sostiene. El día en curso se enseña sin juzgarlo.
- **Actividad de un cliente:** último uso de cualquier miembro (sesión, no solo inicio de
  sesión). El criterio de salida del piloto (cinco organizaciones, cuatro semanas) cuenta
  oportunidades movidas y descartes, no visitas: el registro de tratamientos dice que el
  uso se guarda sin persona ni organización, y sigue siendo así.
- **Privacidad.** Se enseñan recuentos, fechas y estados, no el contenido de las
  oportunidades ni el texto de un descarte (ADR-036). Abrir la ficha de una persona queda
  auditado. No hay «entrar como él».
- **Enlaces y secretos.** El enlace de contraseña va al titular y nunca se enseña.
- **Quitar la verificación en dos pasos** pide sesión reciente y avisa por correo al
  titular ([RFC](../../rfc/2026-12-31-rfc-acciones-de-acceso-del-administrador.md)).
- **Lanzar tareas** usa la GitHub App del vigía, con los permisos que ya tiene. Fuera
  quedan la entrega, las migraciones y las operaciones de datos. No se lanza la que ya
  tiene un run sin terminar.
- **Apagar la IA** es una bandera que mira el control de presupuesto en la API y en los
  trabajos, en un minuto como mucho, y que corta aunque el tope esté en modo aviso.
- **El importe de IA es nocional:** NVIDIA no lo factura. Sirve para saber cuánto falta
  para que el tope corte.

## Lo que no entra

Cohortes, límites o suspensión por organización, cartel en la web, facturas, latencia
histórica, cambiar de propietario, cambiar la versión de un modelo, gasto de IA por tarea y
aviso a todos los usuarios. Con 13 usuarios no cambian ninguna decisión.
