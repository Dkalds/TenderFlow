# Registro de actividades de tratamiento

**Responsable del tratamiento:** el declarado en `NEXT_PUBLIC_LEGAL_RESPONSABLE`
(razón social), `NEXT_PUBLIC_LEGAL_NIF` y `NEXT_PUBLIC_LEGAL_DOMICILIO`, que
`/aviso-legal` publica. **Mientras esas tres variables no lleven datos reales,
este registro está incompleto**: `web/src/lib/legal-placeholder.ts` rechaza los
valores de relleno, `/aviso-legal` no los imprime y el build de producción
lo avisa en su log. Desde el 2026-12-05 avisa en vez de fallar, por decisión
del propietario, hasta que los datos reales estén en Vercel (`shortcut:` en
`web/next.config.ts`).

**Última revisión: 2026-09-06.**

Artículo 30 del RGPD. Este documento no es la política de privacidad —esa es
[`/aviso-legal`](https://outvey.vercel.app/aviso-legal), escrita para el
visitante— sino el registro interno que hay que poder enseñar.

---

## 1. Por qué existe este documento

Hasta 2026-09 la plataforma trataba datos personales —cuentas, solicitudes de
acceso, logs de acceso, comentarios de equipo— sin ningún registro escrito de
qué se trata, con qué base jurídica y durante cuánto tiempo. Los plazos existían
(en `scheduler/retention.py`) pero no estaban publicados, y las categorías de
datos había que deducirlas leyendo el esquema.

---

## 2. Actividades de tratamiento

### 2.1 Cuentas de usuario y autenticación

| | |
|---|---|
| **Finalidad** | Prestar el servicio: identificar a la persona usuaria, mantener su sesión y su organización. |
| **Base jurídica** | Ejecución de contrato (art. 6.1.b RGPD). |
| **Categorías de interesados** | Personas usuarias registradas. |
| **Categorías de datos** | Email, nombre, hash de contraseña (argon2/bcrypt), proveedor OAuth, secreto TOTP cifrado, marcas temporales, dirección IP y navegador de cada sesión, y las diez últimas consultas del Investigador (`consultas_recientes`, desde v176; no van a logs ni a telemetría). De quien activa los avisos en un dispositivo, la dirección que le da el servicio push de su navegador y las claves con que se cifra lo que se le manda (`push_subscriptions`, desde v255; no van a logs ni al export, que solo dice qué servicio es). |
| **Destinatarios** | Proveedor de base de datos (Supabase) y de cómputo (Render), ambos como encargados. Proveedores OIDC (Google; Microsoft cuando exista) como responsables independientes del lado de su identidad. Con los avisos en el dispositivo, el servicio push de su navegador (Google, Mozilla, Apple o Microsoft; ver [subencargados](subencargados.md)). |
| **Transferencias internacionales** | Sí, según la región del proveedor. Ver §4. |
| **Plazo** | Mientras la cuenta exista. El borrado autoservicio (`DELETE /me`) anonimiza y borra las consultas recientes y la biblioteca de documentos personal; `access_log` se purga a los 180 días y una sesión, a los 30 de terminar. El dispositivo de los avisos se borra al desactivarlos, al cerrar su sesión, cuando su servicio push dice que ya no existe o con la sesión caducada. |
| **Medidas de seguridad** | Cifrado en tránsito y en reposo, CSRF firmado con HMAC, scopes por API key, rate limiting, auditoría encadenada por SHA-256. |

### 2.2 Solicitudes de acceso desde la superficie pública

| | |
|---|---|
| **Finalidad** | Atender la petición de acceso a la plataforma. |
| **Base jurídica** | Consentimiento explícito en el momento de la recogida (art. 6.1.a). |
| **Categorías de interesados** | Visitantes que rellenan el formulario. |
| **Categorías de datos** | Email y el texto que la persona escriba. |
| **Plazo** | **24 meses**, publicado en el aviso legal y aplicado por `retention_cleanup`. Es el único plazo que además es una promesa hecha al visitante: ver [SECURITY.md](../SECURITY.md#retención-de-datos). |
| **Derechos** | Acceso, rectificación, supresión, oposición y portabilidad por el buzón de `/aviso-legal`. |
| **Decisión automatizada** | Una regla concede sola el acceso a un correo de empresa (`services/concesion_automatica.py`). Nunca lo deniega: lo que no concede lo decide una persona. |

### 2.3 Colaboración de equipo (dato corporativo)

| | |
|---|---|
| **Finalidad** | Que una organización trabaje sus oportunidades: seguimiento, comentarios, tareas, decisiones. |
| **Base jurídica** | Ejecución de contrato con la organización cliente. |
| **Categorías de datos** | Identificador de la persona autora, contenido que ella escribe, marcas temporales. Para rellenar los documentos de la oferta (CU-46): nombre y cargo de quien firma, y persona, teléfono y correo de contacto, que pueden no ser de un usuario. **No** se guarda su DNI. |
| **Quién es el responsable** | **La organización cliente**, no la plataforma. La plataforma es **encargada** (ver el [anexo de encargo](anexo-encargo-tratamiento.md)). |
| **Plazo** | Mientras la organización exista. Su borrado se lleva el dato corporativo; el dato personal de cada miembro sobrevive con ellos, según [ADR-030 §D](../adr/ADR-030-identidad-user-id-y-oidc.md). |

#### Biblioteca de documentos

Dentro de este tratamiento, la organización puede guardar documentos que
reutiliza entre ofertas (`organization_documents`):

| | |
|---|---|
| **Categorías de datos** | Lo que contenga cada fichero. Uno de los tipos es el **currículum**, así que es de esperar dato personal de terceros —identificación, formación y experiencia— que pueden no tener cuenta. Además: título, nombre del fichero, vigencia, quién lo subió y cuándo. |
| **Quién accede** | Los miembros activos de la organización. El rol de solo lectura descarga, pero no sube ni borra. |
| **Plazo** | Hasta que alguien lo borra, se borra la organización o, si es la personal, se borra la cuenta. Borrarlo elimina el fichero del almacén y la fila, sin borrado lógico. **Las copias ya añadidas a una oportunidad son adjuntos aparte y se quedan**, salvo al borrar la cuenta (abajo): para suprimir a una persona hay que retirarlas también, y un adjunto retirado conserva su binario hasta que se borra la organización. |
| **Qué no se hace** | No se indexan ni se envían a un modelo. El título y el nombre del fichero no van a los logs ni al rastro de auditoría. |

La organización personal de cada cuenta también tiene biblioteca. Borrar la
cuenta (`DELETE /me`, o anonimizarla desde administración) la cierra primero y
después trata sus ficheros así:

- **Se borran**, fichero y fila, los documentos que haya en esa biblioteca y los
  adjuntos de oportunidades de la organización personal con el mismo contenido
  (misma huella SHA-256), también los ya retirados: son sus copias.
- **Se quedan** los demás adjuntos de esas oportunidades, entre ellos las copias de
  un documento que ya se había quitado de la biblioteca, porque nada las relaciona
  con él. Qué hacer con ellos lo decide el propietario.
- **Se queda** lo subido a una organización compartida: es del equipo.

Si el almacén falla, la cuenta queda borrada igual, se avisa a la persona y lo
pendiente se anota en `audit_log` (`documentos_sin_borrar`) y en el log de
errores. Cada documento pendiente conserva su fila, y volver a anonimizar esa
cuenta (`POST /admin/users/{id}/deactivate`, acción `anonymize`) lo reintenta. El
export (`GET /me/data`) incluye la ficha de cada documento personal, sin el fichero.

### 2.4 Telemetría de producto y errores de cliente

| | |
|---|---|
| **Finalidad** | Detectar regresiones y entender el uso agregado. |
| **Base jurídica** | Interés legítimo (art. 6.1.f): mantener el servicio en funcionamiento. |
| **Categorías de datos** | Ruta sin query string, mensaje de error truncado, versión de build, huella sin identificador. **No** se registran IP, email ni contenido de formularios. |
| **Plazo** | 30 días (`RETENTION_CLIENT_ERRORS_DAYS`). |
| **Nota** | Desde 2026-10-10 el frontend lleva además el SDK de Sentry (`@sentry/nextjs`), activo solo donde existe `NEXT_PUBLIC_SENTRY_DSN`. Revierte D26 del plan complementario («tabla propia, sin SDK»), cuya razón era también de privacidad: sin SDK no había un tercero recibiendo trazas del navegador. Ahora lo hay —Sentry, ver [subencargados](subencargados.md)— y lo que recibe se limita en `web/src/lib/sentry-opciones.ts`: mensaje y stack del error, ruta **sin query string**, `user-agent` y migas de navegación sin query. No recibe cookies, cuerpo de formularios, IP reenviada, email ni grabación de pantalla (sin Session Replay ni trazas). El uso se guarda en `uso_diario` como totales por día (cuántas veces pasó cada evento y cuántos correos salieron), sin persona, organización ni sesión, y sin plazo. El plazo de arriba es el de la tabla de errores; **la retención en Sentry es la del plan contratado (propietario: confirmar)**. |

### 2.5 Datos de contratación pública (sin dato personal por diseño)

| | |
|---|---|
| **Finalidad** | El producto: publicar y analizar licitaciones. |
| **Base jurídica** | No aplica en general — es información pública reutilizable. |
| **Excepción** | Un adjudicatario **persona física** (autónomo) es dato personal, y su NIF lo identifica. La superficie anónima no lo expone: lo verifica `make check-public-surface` con `--strict`. Lo mismo vale para quien se presentó y no ganó: su nombre se guarda sin NIF (`acta_puntuaciones`) y solo se ve con sesión. El texto de las actas que publica el órgano se guarda tal cual (`documento_pages`) y puede traer el NIF: también se ve solo con sesión, al abrir la página citada. El correo y el teléfono que el anuncio da del órgano también pueden ser de una persona: se guardan aparte y sin nombre (`licitacion_contacto`), solo se ven con sesión y se borran con el expediente. |
| **Plazo** | Sin purga: `licitaciones` y `adjudicaciones` son el dato que el producto existe para conservar. |
| **Copia temporal** | `diario_reparaciones` guarda el contenido previo de lo que cambia una reparación masiva, nombres y NIF incluidos, para poder deshacerla. **30 días**, aplicado por `retention_cleanup` ([ADR-043](../adr/ADR-043-reparaciones-sin-ok-previo.md)). |

### 2.6 Lista de supresión del correo

| | |
|---|---|
| **Finalidad** | No volver a escribir a una dirección que rebota o que marcó un correo como no deseado. |
| **Base jurídica** | Interés legítimo (art. 6.1.f): respetar la queja y poder seguir entregando correo. |
| **Categorías de interesados** | Destinatarios del correo del producto. |
| **Categorías de datos** | SHA-256 de la dirección (dato seudonimizado, no anónimo), motivo y fecha. Aparte, un recuento de envíos y rebotes sin dirección. |
| **Plazo** | 365 días desde el último rebote o queja (`RETENTION_EMAIL_SUPRESIONES_DAYS`); 30 días el recuento. El borrado de la cuenta no la vacía: volver a escribir sería el efecto contrario al pedido. |

---

## 3. Encargados del tratamiento

| Encargado | Qué trata | Instrumento |
|---|---|---|
| Supabase | Base de datos (todas las categorías) | DPA del proveedor |
| Render | Cómputo, logs de aplicación | DPA del proveedor |
| Vercel | Frontend, logs de acceso | DPA del proveedor |
| Proveedor LLM | El texto de las preguntas de `/ask` y el contexto del pliego | DPA del proveedor; **el presupuesto y el modo `enforce` acotan el volumen**, no el tratamiento |

**Pendiente del propietario:** archivar el DPA firmado de cada uno y anotar aquí
su fecha. Un encargado sin DPA archivado es un incumplimiento aunque el
proveedor lo ofrezca en su web.

---

## 4. Transferencias internacionales

Los proveedores de §3 pueden tratar datos fuera del EEE según la región
contratada. Los servicios declarados en `render.yaml` usan `region: frankfurt`. La base
de Supabase está en `eu-west-3` (París) y las funciones de Vercel en `fra1` (Fráncfort),
confirmado por el propietario el 2026-12-30.

**Pendiente del propietario:** confirmar la región del proveedor LLM, y anotar el
mecanismo de transferencia (cláusulas contractuales tipo o decisión de adecuación) de los que estén fuera del EEE.

---

## 5. Qué falta para que este registro esté completo

Estas casillas son acción del propietario y **no** las puede rellenar un agente:

- [ ] Razón social, NIF y domicilio reales en `NEXT_PUBLIC_LEGAL_*`.
- [ ] Buzón de ejercicio de derechos operativo.
- [ ] DPA archivado y fechado por cada encargado de §3.
- [ ] Región y mecanismo de transferencia de §4.
- [ ] Delegado de protección de datos: decidir si procede designarlo y anotarlo.

Mientras haya casillas sin marcar, este documento describe el tratamiento pero
no acredita el cumplimiento. Decirlo aquí es preferible a que parezca completo.
