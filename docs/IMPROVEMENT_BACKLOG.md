# Improvement Backlog

Lista viva de mejoras conocidas, priorizadas. **Diseñada para que un agente pueda elegir un ítem y trabajarlo sin pedir contexto extra al usuario.**

## Convenciones

- **Prioridad**: P0 (urgente / bloquea) · P1 (alta) · P2 (media) · P3 (nice-to-have).
- **Riesgo**: bajo (cambio aislado) · medio (afecta varios módulos) · alto (toca core / migra schema / cambia contrato).
- Si añadís un ítem nuevo, copiá la plantilla del final.
- **Estado actual** es la primera línea de cada ítem y dice lo que queda **hoy**, con fecha y clase: `código` (hay que escribirlo), `propietario` (el código está; falta una acción que solo hace el dueño), `medir` (falta mirarlo en producción) o `mixto` (más de una, dicho cuáles). Se **reescribe** cada vez que el ítem avanza, no se apila: el relato de lo hecho queda en git. El **Problema** es el porqué del ítem, no su estado. Quien proponga o planifique a partir de este fichero lee el Estado actual, con `make backlog-estado` (AGENTS.md §0). `check_backlog_freshness.py` falla si falta esa línea, si una nota con fecha es posterior a ella o si cita entre comillas invertidas una ruta del repo que no existe.
- Lo que solo puede hacer el propietario se lista además en [Acciones del propietario](#acciones-del-propietario), con enlace al ítem; una decisión que puede tomar una sesión no va ahí: se borra de ahí en el mismo cambio que cierra la acción.
- Al cerrarlo, no lo dejes tachado aquí: **borralo**. El rastro es el PR que lo resuelve («Cierra: <título>» y la medición en su descripción); una decisión o un procedimiento duraderos van a un ADR, un RFC o un runbook, y el backlog solo enlaza. Las secciones P0-P3 contienen **solo ítems abiertos**.

## Plan 2026-10 — foco de piloto (EN EJECUCIÓN desde el 2026-10-26)

[plans/2026-10-plan-foco-piloto.md](plans/2026-10-plan-foco-piloto.md) fija
**el orden** de lo que queda abierto aquí y **qué se aplaza**. No redefine
criterios: cada ítem conserva los suyos, y el estado se anota en el §8 del plan.
El propietario aceptó las decisiones D50–D58 el 2026-10-26 y revocó D50 el
2026-11-02: el orden de abajo rige.

| Ola | Ítems de este backlog |
|---|---|
| 0 — que funcione lo prometido | P1 «Recuperación de contraseña» (1) y (2); «Acciones del propietario»: el latido del healthcheck |
| 1 — verdad del dato | P2 «condiciones oficiales de CODICE»; P2 «Ver servir al clasificador de informática» |
| 2 — ciclo central | Ítems nuevos B1–B6 del plan (alerta por defecto, ficha para lo que casa, resumen con ficha, checklist asistido, primeros pasos, cierre por NIF) |
| 3 — medir y recortar | P2 «La telemetría de producto» |
| 4 — plataforma y proceso | P1 «[Ola 1 · S1]» (fase 3 de `user_key`); P3 «fechas a `timestamptz`»; P3 «gates stdlib» |
| Aplazados (§4 del plan) | P2 «Encender las fuentes nuevas»; «Acciones del propietario»: Microsoft; P2 «Modelo de baja por lote»; encender la búsqueda por significado (P1 «Poner al día el índice de pliegos»); P3 «Entorno de staging» |

---

## Acciones del propietario

Lo que una sesión no puede hacer: secretos y permisos, altas y pagos, infraestructura con credenciales de dueño, tu máquina, y producto, textos comerciales y RFC de contrato o seguridad. Revisado el 2026-12-30.

Lo que un ítem atribuye al propietario y no está en esta lista no te espera a ti: lo automatiza el [diseño aprobado el 2026-12-30](superpowers/specs/2026-12-30-operacion-sin-intervencion-design.md) (etiquetado, reparaciones de datos, cambios de lectura, fichas) o lo decide una sesión con las condiciones de AGENTS.md §6. Una decisión de producto que no frena nada se queda en su ítem. Lo que no tiene ítem propio está en [Sueltas](#sueltas-las-hace-una-sesión).

**Permisos, secretos y variables**

- `NEXT_PUBLIC_LEGAL_NIF` y `NEXT_PUBLIC_LEGAL_DOMICILIO` reales en Production del proyecto `tenderflow` de Vercel (el 2026-12-30 `/aviso-legal` dice «Pendiente de completar» en los dos); después, restaurar el `throw` del guard legal en `web/next.config.ts` (su `shortcut:` del 2026-12-05), que avisa en vez de romper el build para que `master` se despliegue.
- `NEXT_PUBLIC_CONTACT_EMAIL` en Vercel: `/aviso-legal` publica un buzón de `tenderflow.es`, y ese dominio es de otra empresa con un producto del mismo nombre (visto el 2026-12-30), así que las peticiones de protección de datos irían a un tercero. Poner un buzón tuyo y redesplegar.
- Restos del TACRC, retirado el 2026-12-31. Ninguno hace nada ya: borrar la variable de repo (`gh variable delete TACRC_INDEX_URL`), quitar `www.hacienda.gob.es` de `DOCUMENT_ALLOWED_HOSTS` en Render si está fijada a mano, y del ejemplo: `sed -i 's/,www.hacienda.gob.es//' .env.example`.
- `MCP_PUBLIC_URL` en el servicio `TenderFlow` de Render (la API), con el mismo valor que en `tenderflow-mcp`: sin ella, Ops › Ejecuciones dice «sin dato» en la versión del MCP. Sola no abre nada a los clientes, que además necesitan `MCP_CLIENTES_ENABLED` ([mcp-interno.md](runbooks/mcp-interno.md)).
- Abrir el MCP a los clientes, aprobado el 2027-01-01: confirmar con quien lleva lo legal el encargo de tratamiento ([RFC](rfc/2026-12-26-rfc-asistente-de-cliente-por-mcp.md), cuestión 2) y después `MCP_CLIENTES_ENABLED=true` en Render, en el orden del [paso 5](runbooks/mcp-interno.md).
- `.env.example` no nombra los ajustes que dan acceso al invitar a un equipo ([conceder-acceso.md](runbooks/conceder-acceso.md)); tienen valor por defecto y no hace falta ponerlos en Render: `sed -i '/^# ACCESO_AUTO_MAX_POR_DOMINIO=/a # Al invitar a un equipo, la misma regla con sus topes; se apaga aparte.\n# ACCESO_AUTO_INVITACION=true\n# ACCESO_AUTO_INVITACION_MAX_DIARIAS=50\n# ACCESO_AUTO_INVITACION_MAX_POR_ORGANIZACION=10\n# ACCESO_AUTO_INVITACION_MAX_POR_DOMINIO=3' .env.example`.
- `WEBHOOK_ALLOWED_HOSTS` como variable de Actions, con el mismo valor que en el servicio `TenderFlow` de Render: `gh variable set WEBHOOK_ALLOWED_HOSTS --body '<el valor de Render>'`. Sin ella el cierre de la pasada no envía webhooks: los eventos esperan en la cola y caducan a las 48 horas. El valor de una variable se ve en los logs de Actions, que son públicos: si la lista nombra el dominio de un cliente, pedir antes que los dos workflows la lean de un secret.
- `SIGNING_KEY` como secret de Actions, con **el mismo valor que en Render**: `gh secret set SIGNING_KEY` lo pide sin dejarlo en el historial. Si Render usa `SIGNING_KEYS_JSON`, van ese secret y la variable `SIGNING_KEY_ACTIVE`. El 2027-01-02 llega vacío al cierre, y los resúmenes y avisos salen sin enlace de baja ([correo-transaccional.md](runbooks/correo-transaccional.md) §2.6). Hecho cuando el log del cierre no traiga `email_digest_token_baja_failed` ni `baja_tipo_token_failed`.
- El ejemplo de la web declara `NEXT_PUBLIC_GRAFANA_URL`, que ningún fichero lee ya: `sed -i '/Enlace a los paneles de Grafana/,/NEXT_PUBLIC_GRAFANA_URL=/d' web/.env.example`.
- Check externo del latido (healthchecks.io o equivalente; periodo 6 h, gracia 2 h) con su URL en el secret de Actions `HEALTHCHECK_HEARTBEAT_URL`; lanzar `healthcheck.yml` a mano y ver `latido_enviado` en el log y el ping en el panel ([observability-alerts.md §3.1](runbooks/observability-alerts.md)). Al pasar el cron al worker, la misma URL en `tenderflow-worker`. Sin él, si el cron del healthcheck deja de correr nadie lo nota (`scheduler/latido.py`).
- `VAPID_PRIVATE_KEY` en el servicio `TenderFlow` de Render, para encender los avisos en el móvil: `openssl rand -base64 32 | tr '+/' '-_' | tr -d '='`. Sin ella no se ofrecen. Después, comprobarlo en un iPhone y un Android de verdad ([avisos-push.md](runbooks/avisos-push.md)), y nombrarla en el ejemplo: `printf '\n# Avisos en el móvil (docs/runbooks/avisos-push.md)\n# VAPID_PRIVATE_KEY=\n' >> .env.example`.
- `SENTRY_DSN` en `tenderflow-worker` cuando exista, y opcional en `tenderflow-mcp` ([mcp-interno.md](runbooks/mcp-interno.md)); la API ya lo lleva. Sin probar: que un error provocado llegue sin query string, cookies ni cabeceras fuera de `host`, `user-agent` y `referer`.
- Entrar con Microsoft: activar el proveedor. **Aplazado por el propietario el 2026-12-30**; se retoma cuando un cliente lo pida, y hace falta una cuenta de trabajo de Microsoft 365 para probarlo. El [RFC de vinculación](rfc/2026-12-30-rfc-vincular-microsoft.md) está aprobado y su PR 2 espera a los pasos 1 a 4. El 2026-12-30 está apagado: en Render no existe `OAUTH_MICROSOFT_CLIENT_ID` (la API responde 501) ni en Vercel `NEXT_PUBLIC_OAUTH_MICROSOFT`. Sin la vinculación, una cuenta que ya entra con Google no puede entrar con Microsoft. Pasos: (1) en <https://entra.microsoft.com>, registrar una aplicación para cualquier tenant y cuentas personales, con la URL de retorno web `https://outvey.vercel.app/api/v1/auth/oauth/microsoft/callback`; (2) en *Token configuration*, añadir `email` y `xms_edov` al ID token ([ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md) §3; sin ellos no entra nadie); (3) crear un secreto y guardar `OAUTH_MICROSOFT_CLIENT_ID` y `OAUTH_MICROSOFT_CLIENT_SECRET` en el servicio `TenderFlow` de Render, que al guardarlas despliega `master`; (4) abrir `https://outvey.vercel.app/api/v1/auth/oauth/microsoft/authorize`, seguir su `authorization_url` en el mismo navegador y comprobar que el log no trae `oidc_id_token_email_not_verified`; usar un correo que ya entra con Google, y entonces acabar en `account_other_provider` es el resultado bueno: con otro correo autorizado se crearía una segunda cuenta; (5) cuando esté la vinculación en Ajustes, y no antes, poner `NEXT_PUBLIC_OAUTH_MICROSOFT=1` en Production de Vercel y redesplegar.

**Infraestructura y pagos**

- Subir la base de Supabase de Micro a Small: de 1 a 2 GB de memoria, unos 5 $ más al mes (10 y 15 $ según la [tarifa](https://supabase.com/docs/guides/platform/compute-and-disk) del 2027-01-02). La base ocupa 16 GB y Supabase recomienda Micro hasta 10: lo que no cabe en memoria se lee de disco, y la misma lectura del Radar cuesta 120 ms de media y hasta 6,5 s en frío. Pasos: panel de Supabase → Project Settings → Compute and Disk → Small; corta la base menos de 2 minutos, mejor fuera de una pasada de ingesta. Hecho cuando `SHOW shared_buffers` pase de 256 MB.
- Alertas de pago (`tenderflow-prometheus` y `tenderflow-alertmanager`, unos 17 $ al mes según la tarifa del 2026-12-30): **aplazadas por el propietario ese día**. Se retoman con clientes de pago, o si una caída llega tarde por el correo del healthcheck y Sentry; entonces, la checklist de [observability-alerts.md](runbooks/observability-alerts.md) §5. Hasta entonces, las métricas solo se leen en `/metrics` de la API y desde su último arranque.
- Checklist F3d de Supabase (rotar el rol dueño) — [Verificar checklist F3d post-cutover (hardening Supabase) — solo acciones manuales pendientes](#p1-verificar-checklist-f3d-post-cutover-hardening-supabase--solo-acciones-manuales-pendientes)
- Pagar un worker para sacar la ficha del proceso de la API — [Cola de trabajo y worker: un despliegue mata lo que un usuario pidió](#p1-ola-1--s5-cola-de-trabajo-y-worker-un-despliegue-mata-lo-que-un-usuario-pidió)
- Staging — [Entorno de staging](#p3-entorno-de-staging) (aplazado por el plan 2026-10)
- Techo de memoria de WSL en la máquina de desarrollo: `memory=` y `autoMemoryReclaim` en `%UserProfile%\.wslconfig`, aplicado con `wsl --shutdown` (corta Docker Desktop y las shells de la distro); después, medir otra vez la suite completa y anotarla en [entorno-wsl.md](runbooks/entorno-wsl.md): los 34 min 33 s del 2026-10-11 se midieron con la VM tirando de swap.

**Producto, contrato y textos**

- Dominio propio — [Identidad y equipo](#p1-ola-1--s1-identidad-y-equipo-invitar-sin-cuenta-previa-oidc-y-el-ratchet-de-user_key)
- Casillas de `docs/legal/`, incluido si el registro de tratamientos recoge la memoria de la organización — [Memoria de la organización: ponerla en producción, decidir sus topes y medir sus citas](#p2-memoria-de-la-organización-ponerla-en-producción-decidir-sus-topes-y-medir-sus-citas). Y anotar en él que la frase escrita en el Investigador llega al proveedor de IA (hoy solo consta la de `/ask`), antes de encender la flag `investigador_preguntas`; las otras tres condiciones: `python scripts/medir_adscripcion.py` da 95 % con cadena en PLACSP y PSCP, `make eval-investigador ARGS="--pasadas 3"` sale con 0 (gasta IA) y la pantalla ya usa el endpoint ([spec](superpowers/specs/2026-12-30-investigador-preguntas-design.md) §7). Y en §2.2, que la regla concede también a quien invita un equipo, que no rellenó ningún formulario, y qué plazo tiene la dirección de quien nunca llega a entrar: hoy, ninguno ([RFC](rfc/2026-12-31-rfc-la-invitacion-da-acceso.md), «Riesgos»).
- Registro de tratamientos, por lo nuevo del 2027-01-02: el correo y el teléfono que el anuncio da del órgano, que a veces son de una persona (`licitacion_contacto`, solo con sesión; falta su base jurídica, §2.5), y los servicios push de Google, Mozilla, Apple y Microsoft, que reciben el aviso cifrado. Y antes de poner `LLM_DOCUMENTOS_PROPIOS=true`, que deja a la IA leer el documento de la oferta en «Revisar documento», ese dato en `registro-tratamientos.md` y en `subencargados.md` ([ADR-040](adr/ADR-040-memoria-de-la-organizacion.md)); sin ella el revisor funciona con sus reglas. Además, que un jurista lea los textos de «Recurrir la adjudicación» y del preaviso de prórroga (`services/recurso_adjudicacion.py`, `services/preaviso_prorroga.py`).
- Cuenta de empresa en PLACSP, para saber si sus suscripciones adelantan al feed en un parón. La guía oficial del operador económico (v4.8, §4.6) las describe: anuncios que cumplen un criterio, una vez al día, por correo, RSS o SMS; cuatro por cuenta, con un máximo de tres criterios y el tipo de contrato siempre entre ellos. Pasos: (1) alta de empresa en <https://contrataciondelsectorpublico.gob.es>; (2) cuatro suscripciones por **RSS**: servicios con los CPV 72 y 48, suministros con 48 y 30, servicios con 64 y 50.3, y suministros con 32; (3) leer en el alta si sus condiciones admiten este uso; (4) dejar las cuatro direcciones RSS en el secret de Actions `PLACSP_SUSCRIPCIONES_RSS`. Con ellas una sesión mide, en el siguiente parón, cuántos anuncios traen que el feed no, y solo entonces escribe el conector: el formato del RSS no está publicado y no se programa a ciegas — [Encender las fuentes nuevas](#p2-encender-las-fuentes-nuevas-contratos-menores-y-plataformas-agregadas).
- Preguntar a las 2 organizaciones que retiran oportunidades (la 21, 16 de sus 22, y la 10, su única) por qué lo hacen: 17 de 27 el 2026-12-01.

## Sueltas: las hace una sesión

Sin ítem propio y sin nada que esperar del propietario. Al hacer una, se borra.

- [RFC de la campana antigua](rfc/2026-10-23-rfc-retirada-campana-antigua-y-stream.md), aprobado el 2026-12-30: la fase 2 (borrar) desde el **2027-02-01**.
- [RFC de la retirada del TACRC](rfc/2026-12-31-rfc-retirada-tacrc.md): la fase 2 (borrar `GET /resoluciones` y retirar la tabla `resoluciones_recurso`) desde el **2027-04-01**.
- [RFC del borrado de lo retirado](rfc/2026-12-30-rfc-borrar-lo-retirado.md), aprobado el 2026-12-30: que `clasificar_migracion.py` reconozca la clase, sin `CASCADE`, y que `plan_entrega.py` la aplique tras mirar la copia del día. Hasta entonces cada borrado pide OK.
- Cuota de adjuntos (2 GiB por organización, `PURSUIT_ATTACHMENT_MAX_BYTES_POR_ORGANIZACION`): decidir si descuenta los retirados.
- Corpus CODICE (`tests/fixtures/placsp/`): hay catorce casos reales y once sintéticos sin ejemplar real en el feed (su procedencia, en el README del corpus). Decidir si se queda así o se borran los dos ficticios, 01 y 12.
- RLS declarado en Alembic: que las migraciones por sí solas activen RLS en toda tabla con política por organización, igual que está en producción (visto el 2026-12-31). Va con una migración y un test que lo exija; antes, que `clasificar_migracion.py` decida si activarlo donde ya hay políticas es aditivo.
- Limitar o no `hubs_cpv` (`db/repositories/publico.py`) a divisiones TI: el 2026-12-30 `/cpv` enlaza 1.014 códigos y 420 no son de las divisiones 72, 48, 32 ni 30. Son contratos con tecnología clasificados bajo otro CPV, pero un visitante ve agricultura y alimentos en un radar de TI.
- Variable de repo `PLIEGO_FACTS_ENABLED` (coste LLM): confirmar su valor y si el lote nocturno sigue; el 2026-12-01 extraía de 12 a 23 fichas al día.

---

## P0 — Urgente

_Sin ítems abiertos._

---

## P1 — Alta

### [P1] Poner al día el índice de pliegos y, después, encender la búsqueda por significado
- **Estado actual (2026-12-31):** `mixto` — Trocear ya no frena: quedan 11 documentos con texto sin trocear, 4 de los 3.045 en plazo. Los vectores van a `documento_vectores` (v236), solo los de expedientes en juego (plazo abierto, oportunidad activa o favorito). Primera pasada, 2026-12-31: 171 documentos y 8.959 vectores en 600 s, 15 por segundo, y 3.142 documentos aplazados; con vector, 171 de los 3.364 en plazo (5 %). El índice ya no frena (20 s de inserción en total): se iba esperando a la red entre el runner y la base, de uno en uno y con la CPU parada. Desde ese día van 8 a la vez, durante 1.200 s. En local, con esa espera simulada, pasa de 17 a 57 por segundo. Quedaban unos 204.000 fragmentos y entran de 10.000 a 20.000 al día: de tres a siete noches. Medir: `embed=` en `documentos_embeddings_job_done` de las próximas pasadas y cobertura de lo que está en plazo el 2027-01-07. Código, por este orden: retirar `idx_documento_chunks_embedding_hnsw` (995 MB y 0 usos, medido el 2027-01-02; no aditiva, §6: la prepara v236, que entró el 2026-12-30, así que su PR pasa el control desde el 2027-01-07), repetir la medida de `HNSW_MAX_SCAN_TUPLES` y decidir el modelo. `busqueda-semantica.yml` mide cada domingo con las 19 consultas de `tests/eval/test_eval_semantica.py` y apaga la flag, hoy al 100 %, si con significado sale peor; con el orden nuevo empata (0,947 y 0,947). Propietario: si la quiere entretanto solo para su cuenta, rollout 0 % y su correo, que el proceso no toca; y juzgar las consultas de `tests/eval/test_eval_preventa.py` con preventa. Medir con ella encendida RSS, `fusion_ms` y cuántas listas traen algo que solo llegó por significado; `source=rrf` no lo dice, porque también sale cuando la fusión solo confirma lo que ya trajo el texto.
- **Causa de los ~2 fragmentos por segundo de antes de v236:** el índice HNSW de `documento_chunks` no cabe en los 256 MB de `shared_buffers`. En producción llevaba 200 millones de bloques leídos de disco para unos 535.000 vectores. Reproducido en local con ese tamaño y esa memoria: ~480 lecturas de disco por inserción, ~340 en `halfvec` y 0 con 200.000 filas en `halfvec` (227 MB). El modelo solo da de 40 a 74 fragmentos por segundo en 4 núcleos.
- **Modelo, medido el 2026-12-25** (226 consultas, 22 pliegos con ficha; la página citada entre las 5 primeras): MiniLM 53 %, MiniLM leyendo el fragmento entero 54 %, `multilingual-e5-small` 60 % (IC 95 % de la mejora: 1,5–13 puntos) a 3 veces el cómputo. Cambiarlo obliga a recalcular los de los expedientes en juego (unos 193.000) y a dejar de leer los viejos de `documento_chunks` (`shortcut:` junto a `_VECTOR_SQL`), que son del modelo de ahora y ya no se recalculan.
- **Orden, medido el 2026-12-31** (`tests/eval/test_eval_significado.py`: 350 anuncios en plazo, 1.424 fragmentos, 136 consultas; MRR / recall@10): solo texto, 0,746 / 0,714; como estaba, 0,590 / 0,549; ahora, con lo parecido detrás de todo, 0,750 / 0,730 y ninguna categoría peor. Suben paráfrasis (0,391 / 0,348 → 0,411 / 0,416), catalán (0,353 / 0,433 → 0,359 / 0,454) y el recall de siglas (0,662 → 0,669). **En producción apenas se notará:** las 53 consultas probadas ese día llenan la página solo con el texto, y lo parecido solo entra si queda hueco (un filtro que acote).
- **Decidido (propietario, 2026-12-31):** lo parecido se queda detrás de todo lo que casa por texto. Alternarlos mejora poco el global (0,754 / 0,749) y en 4 de las 136 consultas perdería un expediente que el texto sí trae.
- **Lo que el texto solo no encuentra**, vuelto a medir el 2026-12-31 con los grupos de `db/terminos_busqueda.py` («firewall» ya encuentra «firewalls»): en `test_eval_preventa.py`, MRR 0,941 y recall 0,891; catalán 0,833 (antes 0,72) y sinónimos y siglas 0,714 (antes 0,38). Con los 350 anuncios sigue flojo: recall 0,433 en catalán y 0,348 en paráfrasis. No tienen grupo, entre otras, DPD, VDI, LMS ni «protecció».
- **Área:** scheduler/jobs/documentos_embeddings.py, db/repositories/documentos.py, services/investigador/busqueda.py
- **Problema:** la búsqueda por significado solo encuentra los pliegos con vector, y casi ningún pliego abierto lo tiene. El buscador y el Investigador los encuentran por texto, y el asistente de un expediente ya junta texto y vectores (`services/rag/context.py`).
- **Acceptance criteria:**
  - Cero documentos de licitaciones abiertas sin trocear, medido con fecha.
  - Con vector al menos el 95 % de los documentos troceados de licitaciones en plazo, medido con fecha.
  - Con la flag encendida, `source=rrf` en el log `semantic_search.ok`, el MRR antes y después con `tests/eval/test_eval_investigador.py` (categoría `parafrasis`, línea base 0,333 solo con texto) y con `test_eval_preventa.py` (recall@10 de `catalan` ≥ 0,90 sin que baje otra categoría), y la latencia dentro del presupuesto de `docs/sli-slo.md` § 8.
- **Files de partida:** [scheduler/jobs/documentos_embeddings.py](../scheduler/jobs/documentos_embeddings.py), [config/settings_pliegos.py](../config/settings_pliegos.py), [services/investigador/busqueda.py](../services/investigador/busqueda.py), [runbooks/model-rollback.md](runbooks/model-rollback.md) § «Modelo ONNX de embeddings»
- **Riesgo:** medio — un pliego cerrado sin oportunidad ni favorito solo se encuentra por texto, y si lo que está en juego crece mucho el índice deja otra vez de caber en memoria. Para que el Radar puntúe por significado haría falta además guardar el vector de cada licitación (migración, §6).

### [P1] Medir que el rescate de turnos devuelve a la ingesta las pasadas que GitHub descarta
- **Estado actual (2026-12-31):** `medir` — El vigía que relanza los turnos descartados (`scheduler/vigia_turnos.py`, un hilo de la API; `rescate-turnos.yml` queda de respaldo) funciona: el 2026-12-31 relanzó `scrape-daily.yml` y `healthcheck.yml`. Desde ese día vigila también `pliegos.yml` y `modelos-ia.yml`: el primero no tuvo pasada programada ni el 30 ni, a las 12:02 UTC, el 31, y el segundo no había corrido nunca. Desde el 2027-01-01 también `reprocesos.yml` y `relectura-pscp.yml`, a su hora y sin contar como hecho un turno cedido a la ingesta. Medir desde el 2027-01-06, en el informe mensual o en `ops_events`: pasadas por día (`mv_canonicas_refresh`), turnos relanzados (`turno_relanzado`) y turnos sin ningún run; los de `pliegos.yml` y `modelos-ia.yml`, y si algún día `pliegos.yml` lee dos veces, con la API de Actions. Punto de partida: del 12-20 al 12-29, entre 2 y 7 pasadas completas al día (media 4,0 de 6).
- **Área:** .github/workflows/{rescate-turnos,scrape-daily,healthcheck,pliegos,modelos-ia}.yml, scheduler/{rescate_turnos,vigia_turnos}.py
- **Problema:** GitHub descarta `schedule` con carga, sobre todo en el minuto 0. La ingesta llegó a pasar 35,9 h sin correr y el healthcheck 28,9 h, y `pliegos.yml` arrancaba entre 8 y 12 h tarde (medido el 2026-12-06).
- **Acceptance criteria:**
  - Una semana sin huecos de más de 7 h en `scrape-daily` ni de más de 9 h en `healthcheck`, medida con la API de Actions; si las pasadas dobles (rescate y turno retrasado seguidos) pasan de una al día, subir el umbral.
  - En esa semana, `pliegos` y `modelos-ia` corren todos los días.
- **Files de partida:** [scheduler/rescate_turnos.py](../scheduler/rescate_turnos.py), [.github/workflows/rescate-turnos.yml](../.github/workflows/rescate-turnos.yml)
- **Riesgo:** bajo — solo encola workflows que ya existen, y no relanza nada si no sabe cuándo corrió el último.

### [P2] Ver servir al clasificador de informática y borrar lo que queda del binario SAP
- **Estado actual (2026-12-30):** `mixto` — El modelo «es TI» se examina con pliegos, se entrena, se activa y se retira solo ([ADR-045](adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md), `nivel1.yml`), y el binario SAP ya no se entrena ni se sirve. Probado con lectores simulados; nunca con los de verdad. Medir: el control de la primera pareja, cuántos «no» trae la zona difícil y la fecha de la primera activación ([runbook](runbooks/clasificador-ti.md)). Código, cuando haya una versión servida: borrar `SAPClassifier` y lo que solo lo usa.
- **Área:** scheduler/jobs/nivel1.py, services/examen_nivel1.py, services/ml/{nivel1_ciclo,sap_classifier,classifier_pipeline,promotion}.py, services/ml_eval.py
- **Problema:** el gate pide 10 «no» en CPV 48/72 sin palabra clave dentro del holdout, que es la mitad del 10 % reservado, y ahí casi todo es informática: puede tardar meses. Mientras, no hay clasificador que enseñar (D55), que es como estaba.
- **Acceptance criteria:**
  - Anotados con fecha el control de los lectores y las cuentas del examen tras dos semanas. Si los «no» no van a llegar, decidir con esa medida si se amplía la reserva; el gate no se relaja.
  - Con una versión servida un mes, borrados `services/ml/sap_classifier.py`, su parte de `services/ml/promotion.py` y `services/ml_eval.py`, `scripts/{sample,revisar}_golden_candidates.py`, el `train` de `scripts/ml_clasificadores.py`, `scraper/ml_classifier.py` y los `ML_*` que solo leen ellos; `scheduler/drift_monitor.py` y `scheduler/drift_report.py` dejan de nombrar `sap_classifier` por defecto.
- **Files de partida:** [services/ml/nivel1_ciclo.py](../services/ml/nivel1_ciclo.py), [services/ml/sap_classifier.py](../services/ml/sap_classifier.py)
- **Riesgo:** bajo — sin versión activa no cambia lo que se ve.
- **Historial:** los tres ítems del clasificador SAP que este sustituye, en `git show ffee66cf3:docs/IMPROVEMENT_BACKLOG.md`.

### [P3] Confirmar en producción los umbrales nuevos de verdad del dato
- **Estado actual (2026-12-30):** `medir` — corregido en código ([ADR-049](adr/ADR-049-cada-umbral-tiene-consecuencia.md)): cada umbral declara su consecuencia, avisa una vez por cambio y se recalibra solo; la UTE no cuenta acuerdos marco, los negativos sembrados salen de la cuenta y la baja que se enseña ya no mide adjudicaciones parciales. Los umbrales de partida salen de cifras del 2026-12-30, no de una medición con el código nuevo.
- **Medido (2026-12-30, universo tecnológico con base sin IVA):** sin lotes publicados, 25.190 adjudicaciones (25.073 de importe único); con lote, 12.500 (12.060 de importe único, 64 con hermana sin importe); sin decir el lote, 3 con varios publicados y 1 con uno solo. Ningún par difiere en céntimos. La baja media pasa de 13,65 % (28.861 filas) a 11,84 % (27.528): fuera, 589 de TED, 338 parciales, 316 precios unitarios, 89 con un importe que no es la base y 1 sin decir el lote.
- **Área:** services/verdad_dominio.py, db/domain_truth_audit.py
- **Problema:** el límite de la UTE (0,29 %) es una cota y nadie ha mirado, uno a uno, si los grupos de cuatro o más empresas son acuerdos marco. El de las adjudicaciones fuera de la baja (4,9 %) sale de la muestra del 20 %.
- **Acceptance criteria:** una semana de `domain-truth.yml` sin repetir avisos, `pct_excluidas` medido con toda la base y dentro de su límite, y una muestra de `filas_de_marco` contrastada con su anuncio.
- **Files de partida:** [services/recalibracion_verdad.py](../services/recalibracion_verdad.py), [db/domain_truth_audit.py](../db/domain_truth_audit.py)
- **Riesgo:** bajo — solo lectura.

### [P2] Medir en producción los documentos de TED y PSCP tras el despliegue
- **Estado actual (2026-12-31):** `mixto` — La lectura de documentos y condiciones de TED y PSCP está desplegada; quedan mediciones, dos acciones y dos flecos. Medir: las condiciones de TED y de la PSCP, si drenan los documentos reencolados y si vuelve a contestar el portal de Navarra (viñetas de abajo). Propietario: lanzar el pase del atraso de la PSCP (`backfill_documentos_pscp`) que da su apartado de [cobertura](regional-source-coverage.md#criterios-solvencia-y-lotes-de-la-pscp-desde-el-2026-12-26) y decidir la asimetría de CPV. Código: los pliegos de las agregadas de Navarra, el procedimiento que solo está en el aviso TED y, opcional, `EsperadasPorTed` en agregadas.
- **Medido, convocatorias TED sin pliegos** (2026-12-31, primera pasada con el emparejamiento por valor, run 52903805344): de las 42 abiertas sin pliegos de antes, 7 ya los enseñan, 6 porque ese día llegó su expediente y 1 por el valor, que hizo 10 parejas, todas buenas. De las otras 35, 9 son de Galicia, 7 de Navarra, 6 de Cataluña, 5 de Andalucía y 8 de otras zonas. Con las 28 que entraron ese día, son 63 de 360.
- **Medir, portal de Navarra:** `hacienda.navarra.es` no contesta a la pasada desde el 2026-12-30 (`ted_pliegos_en_origen` con `fallidas=2`), ni desde otra nube; no se sabe si está caído o rechaza esas IP. Mientras siga así, dar pliegos a sus agregadas no sirve de nada.
- **Medir, condiciones de TED** ([cobertura](regional-source-coverage.md#criterios-solvencia-y-lotes-de-ted-desde-el-2026-12-25)): `ted_condiciones_leidas` en el log, y cuántas TED vigentes enseñan criterios propios o de su pareja (190 de 295 antes; se esperan unas 239).
- **Medir, condiciones de la PSCP:** la primera pasada (2026-12-26, run 51891543853) leyó en 120 s 74 de las 138 vigentes: 58 con criterios, 63 con solvencia y 51 con garantía. Falta ver que las siguientes llegan a las 64 restantes, que van delante. La tramitación, la duración y la descripción de las ya guardadas (0 de 138) las completa `relectura-pscp`.
- **Medir, plazo y lote de la PSCP** tras la primera `relectura-pscp` (sábados, 21:52 UTC): el 2026-12-31, 8.641 de los 9.351 contratos con CPV 48/72 adjudicados, resueltos o en ejecución desde 2023 no tenían fin ni duración, y solo 2 de 88.796 adjudicaciones tenían lote. Deben quedar unos 280 sin plazo (ya no están en el dataset, no lo traen legible o los lotes se contradicen). Renovaciones los enseña desde ese día: contar los de la PSCP que vencen en un año (434 antes de la relectura, unos 2.300 esperados después) y lo que tarda el listado (585 ms medidos).
- **Medir, documentos** (última cuenta, 2026-12-01): 1.278 de los 1.854 rechazos del cortafuegos reencolados el 2026-11-19 seguían `pending`, 899 de ellos anexos, que van detrás. De lo procesado después, 530 `extracted`, 144 `unsupported` (123 otra vez `text/html`) y 40 `error`. De los pliegos bajados en origen quedaba 1 de 72 sin bajar; `ted_pliegos_descargados` está en el log, no en SQL.
- **Código pendiente:**
  - Las agregadas de Navarra (10 de 194 con pliegos) solo los reciben si tienen un aviso TED: `documentos_de_navarra` no se llama para las demás.
  - El `procedimiento` no se completa desde TED. Medido el 2026-12-31: les falta a 59 canónicas con pareja; a las 41 de la PSCP se lo da su dataset en `relectura-pscp`, y de las otras 18 TED lo dice en 17 (`procedure-type` de la Search API). La pareja por valor estimado se retira sola, así que el dato copiado tiene que irse con ella.
- **Área:** scraper/documentos_plataforma.py, scraper/connectors/{ted,pscp,placsp,placsp_agregadas}.py, services/dedupe.py, db/repositories/{dedupe,documentos}.py, config/settings_scraper.py
- **Problema:** hasta el 2026-10-02 ninguna fila TED ni PSCP tenía documentos. Desde entonces una convocatoria TED enseña los pliegos de su pareja o los que se bajan en origen, y falta comprobar que llegan.
- **Cobertura:** el 2026-11-19, 46 de las 259 convocatorias TED vigentes no enseñaban ningún pliego, y la bajada en origen (`TedConnector.pliegos_en_origen`, Navarra y la Junta) resolvía 15. De las otras 31, `robots.txt` excluye la ficha de PLACSP (8) y el buscador y las descargas de Madrid (4); el resto se reparte entre Euskadi, Galicia, la PSCP por perfil, el portal de la Comisión y casos sueltos. El 2026-12-01, TED↔agregadas sumaba 467 parejas `confirmed` y 5 `pending`, y las 173 filas `inclusion_reason = 'referencia_ted'` eran todas canónica de una TED.
- **Decisiones:** BT-22 se confirma también por valor estimado, solo si el expediente tiene una única candidata (`services.dedupe._elegir_canonica_por_referencia`). Sin referencia común, el valor empareja solo con otra prueba ([ADR-026](adr/ADR-026-caminos-de-lectura-y-precedencia-tecnologica.md)); los avisos con el plazo vencido no se vuelven a leer, así que conservan su duplicado; subir la versión de `relectura-ted` arreglaría la mayoría. Un número de expediente sin el perfil del órgano en el aviso no se busca, porque se repite entre órganos.
- **Al añadir un portal:** `DOCUMENT_ALLOWED_HOSTS` está fijada en Render con la lista completa. Un host nuevo hay que añadirlo también allí, o borrar la variable para volver al valor del código; si no, la descarga bajo demanda lo rechaza con «Host no incluido».
- **Acceptance criteria (lo que queda):**
  - Las mediciones de arriba, anotadas con fecha.
  - Medir a la semana las agregadas andaluzas vigentes con documentos (`placsp_agregadas_documentos_andalucia` en el log) y cuántas de las 10 convocatorias TED con pareja sin documentos los reciben.
  - Decidir la asimetría de CPV: la PSCP guarda sin etiqueta de tecnología lo que entra solo por CPV 48/72 (48 de 122 convocatorias vigentes el 2026-10-03) y no lo publica, mientras su anuncio TED sí.
  - Las 6 descartadas por la puerta se cerrarían haciendo en agregadas lo que `EsperadasPorTed` hace en el feed principal, por BT-22 en vez de `idEvl`, lo que pide guardar el BT-22 del aviso (cambio de esquema).
- **Files de partida:** [scraper/documentos_plataforma.py](../scraper/documentos_plataforma.py), [db/repositories/documentos.py](../db/repositories/documentos.py), [config/settings.py](../config/settings.py)
- **Riesgo:** bajo — sobre todo observación.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P1] Verificar checklist F3d post-cutover (hardening Supabase) — solo acciones manuales pendientes
- **Estado actual (2026-12-30):** `propietario` — hecho el paso a `tenderflow_app` en GitHub y Render, con `DATABASE_ADMIN_URL` aparte, y comprobado en producción que `v52_rls_lockdown` está aplicada y que `anon` y `authenticated` no tienen permisos en ninguna tabla. Turso, revocado y sin secrets (lo confirma el propietario). Falta rotar la contraseña del rol dueño (paso 10 de la Parte 1 del runbook).
- **Área:** docs/runbooks, GitHub Settings, Supabase Dashboard
- **Problema:** la contraseña del rol dueño, que bypassa la RLS, viajó en el runtime hasta el 2026-12-30: si se filtró, da acceso total a la base. Lo que falta pide credenciales que un agente no tiene (AGENTS.md §6).
- **Acceptance criteria (todas acciones del usuario — checklist ejecutable en el runbook):**
  - Password del rol dueño rotada; `DATABASE_ADMIN_URL` reconstruida con `sslmode=verify-full`.
- **Files de partida:** [docs/runbooks/persistence-tripwires.md](runbooks/persistence-tripwires.md) (Partes 1 y 2: el cutover y sus controles), [docs/SECURITY.md](SECURITY.md) (rotación de la password, `verify-full` y Data API), [scripts/setup_pg_roles.sql](../scripts/setup_pg_roles.sql)
- **Riesgo:** bajo — al rotar, un cliente que siga conectando como dueño se cae; el paso 10 dice cómo mirarlo antes.

### [P1] [Ola 1 · S1] Identidad y equipo: invitar sin cuenta previa, OIDC y el ratchet de `user_key`
- **Estado actual (2026-12-30):** `mixto` — Las tablas de usuario ya se leen por `user_id`; queda sacar `user_key` de los 28 ficheros que aún la nombran (`python scripts/check_user_key_ratchet.py --list`). Código, por orden: los que pueden bajar sin decisión, `user_id NOT NULL` y dejar de escribir `user_key`. También sin espera, quitar `user_key` del payload de `watchlist_rule.matched` ([RFC](rfc/2026-09-18-rfc-retirar-user-key-payload-watchlist-rule-matched.md) aprobado; no hay ningún webhook dado de alta). Propietario: el dominio propio (S1.3). Retirar la columna es irreversible y pide su RFC (AGENTS.md §5).
- **Qué retiene los 28 ficheros:**
  - `me.py`, por el campo `user_key` de `GET /me/profile` y el borrado RGPD; el borrado RGPD por clave sin id; y los `db/` cuyo SQL nombra la columna.
  - `services/watchlist.py`, puerta del ratchet de outbox: sacarla pide borrar sus tests, con OK.
  - No bajan sin decisión: el enlace de baja de alertas, la paridad de `follows` y el DTO `FollowItem.user_key`.
- **`user_id NOT NULL`:** ningún dato de producción lo impide (0 de 70 filas sin id en las siete tablas de seguimiento, digests y filtros, 2026-12-01). Lo frenan el código, que anonimiza `watchlist_cpv` con `user_id` nulo, y los tests que siembran sin id.
- **Área:** api/routes/auth/, services/organizations.py, db/repositories/organizations.py, db/users.py, shared/identity.py, scripts/check_user_key_ratchet.py
- **Problema:** la identidad interna se derivaba del correo (`user_key`), así que cambiar de correo era cambiar de clave primaria de facto. La otra mitad del ítem, invitar a quien no tiene cuenta, ya existe (`invite_member_by_email`); `add_member_by_email` sigue rechazándolo a propósito, porque es el alta directa.
- **Decisiones ya tomadas:** D17 → Entra ID multi-tenant reutilizando `OAUTH_ALLOWED_DOMAINS` y `access_grants`, solo con `xms_edov` ([ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md)). D18 → ratchet y migración aditiva por olas. El predicado dual `_IDENT` de `db/` no es inyección y se va con la columna.
- **Acceptance criteria:** el ratchet de `user_key` en cero, `shared/identity.py::user_key_from_email` sin llamadas de producción y `make status` sin el bloque de `user_key`; un cambio de correo conserva favoritos, reglas, vistas, descartes, notificaciones y oportunidades. Dominio propio (S1.3, acción del dueño): `/`, `/sitemap-index.xml` y una ficha pública responden en él con `canonical` y JSON-LD que lo usan, `seo.spec.ts` pasa contra él y el subdominio de Vercel redirige con 308.
- **Files de partida:** [services/organizations.py](../services/organizations.py), [api/routes/auth/](../api/routes/auth/__init__.py)
- **Riesgo:** medio — dejar de escribir `user_key` toca avisos, seguimientos y borrado RGPD; retirar la columna no tiene vuelta atrás.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P1] [Ola 1 · S2] La organización no sabe quién es: NIF, capacidad y go/no-go asistido
- **Estado actual (2027-01-02):** `mixto` — S2.1–S2.4 y B1–B5 del plan 2026-10 están en código. Una cuenta nueva empieza por el NIF de su empresa en Resumen: la propuesta trae de sus contratos las tecnologías, las referencias y si es pyme, y solo las tecnologías quedan como filtro (CU-53). El ENS y el domicilio salen del registro del CCN, que la ingesta lee cada semana (paso `registro_ens`, desde el 2027-01-02). Medir el día del despliegue: `SELECT COUNT(*) FROM certificados_ens` da unas 2.600 filas; si está vacía, el CCN no responde a las máquinas de GitHub, que están fuera de España. Medir: a las 20 altas con NIF, si más de una de cada cuatro sale `nada`, se vuelve a la fuente de datos de pago; `SELECT valor, SUM(n) FROM uso_diario WHERE evento = 'perfil_configurado' AND propiedad = 'alta' AND valor <> 'sin_nif' GROUP BY valor`. Medir también el cierre al detectar una adjudicación a un NIF propio (B6): el 2026-12-01 aún no había ningún caso. De las 16 organizaciones de antes, 13 no tienen tecnologías ni CPV: el Radar y el Resumen se lo preguntan a quien las administra, salvo que ya puntúe con su perfil personal o con las referencias de la empresa (CU-10). Medir cuántas contestan, sin contar las de esa excepción, y ahí las primeras oportunidades y reglas guardadas. Propietario: qué se hace con las que no contesten. Código: Equipo › Empresa edita del ámbito de mercado las tecnologías, las comunidades y el importe mínimo; ninguna pantalla edita `cpvs`, `importe_max`, `tipos_organo` ni `procedimientos_excluidos` de `OrganizationSettings`. El Radar ya lo aplica entero; la alerta por defecto, las cinco primeras tecnologías (o CPV), las comunidades y el importe mínimo.
- **Área:** services/go_no_go.py, db/repositories/organization_capabilities.py, services/pursuit_awards.py, services/analytics/affinity.py, web/src/app/(dashboard)/equipo
- **Problema:** sin NIF, tecnologías ni ámbito declarados, el producto no puede cerrar una oportunidad por adjudicación propia, contrastar la solvencia del pliego ni avisar de lo que encaja. El código ya lo permite; lo que falta es que las organizaciones lo tengan declarado y puedan editarlo.
- **Decisión ya tomada (2026-09-06):** D11 → tablas propias (`organization_nifs`, `organization_capabilities`), no un JSON en `settings_json`, porque el cierre por NIF y el contraste de solvencia se resuelven en SQL.
- **Acceptance criteria:** medidas las primeras oportunidades y reglas de las 13 organizaciones y un cierre por NIF propio, y editable en la web el ámbito de mercado. El veredicto del checklist nunca decide por el usuario: `cumple | no_cumple | desconocido`, ningún `cumple` sin `EvidenceRef`, y `desconocido` cuando falta el dato — es la misma regla de ADR-014 aplicada a una decisión en vez de a una cifra.
- **Files de partida:** [shared/dto/organizaciones.py](../shared/dto/organizaciones.py)
- **Riesgo:** bajo — el ámbito es JSON en `settings_json`, sin migración; el golden `golden_go_no_go.jsonl` es la red del veredicto.

### [P1] [Ola 1 · S5] Cola de trabajo y worker: un despliegue mata lo que un usuario pidió
- **Estado actual (2026-12-30):** `propietario` — No queda código: la cola conserva el trabajo ante un despliegue y la vacía la API ([ADR-028 §G](adr/ADR-028-cola-de-trabajo-y-worker.md)). El dueño decidió no pagar un worker y dejar el cron en GitHub Actions; en Render solo existen la API y `tenderflow-mcp`. Queda abierto el §A del ADR, sacar la extracción del proceso de la API, que no tiene destino mientras no se pague un worker: es decisión del propietario.
- **Área:** services/jobs.py, db/repositories/jobs.py, scheduler/worker.py, api/routes/jobs.py, scheduler/pipeline_runs.py, render.yaml
- **Problema:** la extracción de la ficha comparte proceso con la API, que es lo que §A quería evitar. El parseo del PDF va en un proceso aparte, así que lo que comparte es sobre todo la espera al LLM y la lectura de DOCX y OpenDocument.
- **Descartado:** el worker en el plan `free` de Render, porque hiberna a los ~15 min, y el cron como proceso hijo de la API, revertido el 2026-11-10 por decisión del dueño.
- **Si se retoma:** plan de pago, los pasos del [runbook del cutover del cron](runbooks/cutover-cron-al-worker.md), devolver a `deploy.yml` el paso del worker con su secret `RENDER_WORKER_DEPLOY_HOOK_URL` y poner `JOBS_CONSUMIDOR_EN_API=0` en la API.
- **Acceptance criteria:** la extracción corre fuera del proceso de la API. Los criterios de la cola ya se cumplen, con sus tests en `tests/test_s5_cola.py` y `tests/test_s5_worker.py`.
- **Files de partida:** [scheduler/worker.py](../scheduler/worker.py), [services/jobs.py](../services/jobs.py)
- **Riesgo:** medio — servicio nuevo en producción y cambio del camino por el que se sirve la ficha.

---

### [P1] Recuperación de contraseña: comprobar la entrega en producción y decidir lo que la auditoría dejó fuera
- **Estado actual (2026-12-30):** `medir` — No queda código: faltan dos comprobaciones en producción. La de la entrega la hace sola cada miércoles `recuperacion-contrasena.yml` ([correo-transaccional.md §6.1](runbooks/correo-transaccional.md#61-la-prueba-semanal)): falta ver su primera pasada, que se puede adelantar lanzándolo a mano. Las credenciales de correo están en Render desde el 2026-11-08, pero nadie ha pedido un reset desde entonces (10 solicitudes en total, la última del 2026-10-24). Medir también: los pasos 4 a 6 de la verificación del [runbook de IP](runbooks/ip-del-cliente.md) y que `CF-Connecting-IP` llega al MCP.
- **Área:** services/password_reset.py, api/routes/auth/, api/middleware.py, mcp_server/servidor.py, variables de Render (acción del usuario)
- **Problema:** de la auditoría del issue #243 ([RFC](rfc/243-recuperacion-contrasena-local.md)) quedan dos puntos; los otros seis están hechos.
  1. **[P1] La entrega del correo en producción no está comprobada.** Si el transporte falla, quien pide el enlace lee «te llegará un enlace» y no llega nada: el 2026-10-24, antes de poner las credenciales, le pasó a un usuario real. En el log se ve como `password_reset_email sent=false` o, si falta la URL del frontend, `password_reset_frontend_url_unavailable`. El alta con contraseña depende del mismo correo.
  2. **[P1] La IP con la que cuentan las cuotas.** La API contaba por nodo del proxy de Render, y un usuario podía agotar a los demás la cuota de recuperación y el bloqueo de login. Se resolvió con el secreto de origen que Vercel añade y la API verifica ([RFC](rfc/2026-10-24-rfc-ip-del-cliente-tras-vercel-y-render.md), opción B). Comprobado en el log de Render el 2026-11-07: la IP es pública, distinta por persona y estable en la sesión. Descartado ampliar `FORWARDED_ALLOW_IPS`, porque el salto siguiente es la salida de Vercel, común a todos.
- **Acceptance criteria:**
  - (1) Una pasada de `recuperacion-contrasena.yml` en verde y sin aviso amarillo (el amarillo dice que el buzón no se pudo leer y solo se comprobó el envío). Anotada con fecha, y con el backend de correo que usa la API.
  - (2) Del runbook de IP: la petición directa a Render con un secreto falso no elige su IP, la cuota de logins fallidos es por persona y `/me/sesiones` enseña la IP del visitante.
  - (MCP) `CF-Connecting-IP` llega al servicio ([mcp-interno.md](runbooks/mcp-interno.md)): sin ella, los cubos por IP del DCR y de `/authorize` son por nodo de Cloudflare. Se mira en el log de Render, porque el `audit_log` del MCP no guarda la IP.
- **Files de partida:** [services/password_reset.py](../services/password_reset.py), [api/middleware.py](../api/middleware.py), [mcp_server/servidor.py](../mcp_server/servidor.py), [docs/runbooks/correo-transaccional.md](runbooks/correo-transaccional.md)
- **Riesgo:** medio — son comprobaciones, pero lo que salga de (2) toca la base del rate limiting.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

## P2 — Media

### [P2] Auditorías del 2026-11-04 y del 2026-11-16: lo que quedó pendiente
- **Estado actual (2026-12-31):** `mixto` — Lo que arreglaron las dos auditorías está en código y aplicado, y el listado de `/publico` pagina hasta 10.000. Código: falta el cursor `despues_de` del sitemap ([RFC del `offset`](rfc/2026-11-06-rfc-offset-publico.md)), y las notas menores de abajo. Medir: la latencia de la agenda con reglas con banda y el `EXPLAIN` de sus consultas. Propietario: las decisiones de la lista de abajo.
- **Área:** cola, retención, empresas, API pública, organizaciones, correo, frontend, avisos, healthcheck.
- **Problema:** lo que no entró en las ramas de arreglo porque pide una migración (AGENTS.md §6), un RFC o una decisión del propietario, y las notas menores que se quedaron fuera de #753.
- **Decisiones del propietario:**
  - **Alta directa de un miembro:** no pide su aceptación y su respuesta distingue cuenta existente de invitación. Cambiarlo altera CU-12 y la UI de `/equipo`.
  - **Externos del informe semanal:** no tienen `List-Unsubscribe`, porque no hay mecanismo de baja para quien no es cuenta.
  - **Alertas de competidores anteriores a v129** (sin `user_id`): siguen yendo al correo guardado.
  - **Punto 14:** los recordatorios de plazo saltan en cada ventana cruzada. **Punto 26:** el bulk recorre de lo más nuevo a lo más antiguo.
  - Qué se hace con la tabla `user_event_prefs`, que ya nadie escribe.
  - `_TEMPERATURE` de `llm/providers/anthropic_provider.py` está definida y no se envía (OpenAI y NIM sí mandan 0,2).
  - OK para borrar la tabla `mat_top_empresas_ccaa`: v58 la borró, pero seguía en producción con 179 filas del 2026-07-27 y sin código que la use.
- **Notas de código abiertas:**
  - Mi perfil y el error de aplicar los pesos no explican el mínimo de 5 cierres por lado (`PESOS_MINIMO_CIERRES_POR_LADO`): con 25 perdidas y ninguna ganada dicen «hacen falta 20 cierres (llevas 25)».
  - `services/ml/baja_model.py` escribe `granularidad` en los metadatos y nadie la lee.
  - La cabecera `Link` de `api/identidad.py` lleva el id sin codificar, y el `DISTINCT ON` de `vencimientos_entrando` (`db/repositories/cuentas.py`) no fija qué `fecha_fin` gana. Sospecha sin confirmar: que `services/contract_events.py` escriba su cursor fuera de la transacción del lote cause algún problema.
- **Se queda como está, a propósito:**
  - Los CSV con coma del CRM (los fija `docs/integraciones/crm.md`) y del `?format=csv` del bulk (contrato de API).
  - `replace_adjudicaciones` y `replace_lotes` (`db/upsert.py`), que solo siembran tests, y las funciones de `db/` que solo llaman los tests para comprobar código vivo: `get_events_by_type`, `reabrir_reclamos_caducados`, `get_history`, `clave_canonica_agrupable_sql`, `mark_read` y `get_unread_ids`.
- **Acceptance criteria:**
  - Cada migración, con su OK, en una revisión nueva de Alembic y con un `EXPLAIN` antes/después.
  - El cursor `despues_de` del sitemap de `/publico`, y su `offset` retirado.
  - Una decisión escrita sobre el consentimiento del alta y la baja de los externos.
- **Files de partida:** [api/routes/publico.py](../api/routes/publico.py), [services/organizations.py](../services/organizations.py), [scheduler/jobs/informes_programados.py](../scheduler/jobs/informes_programados.py)
- **Riesgo:** medio — migraciones y un cambio de contrato público.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P2] Medir y recalcular las etiquetas de tecnología tras las reglas de precisión (2026-10-30)
- **Estado actual (2027-01-01):** `medir` — Código y tres recálculos hechos. Ya nadie revisa la muestra a mano: la leen dos modelos cada semana, las palabras que fallan se apagan solas y SAP se quita donde no lo nombra nadie ([ADR-045](adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md)). La primera semana (83 contratos, lectores aún sin aprobar) dio título 52 de 60, modelo 77 de 96 y pliego 69 de 83, y solo 3 de los 40 casos de control que nombran a un fabricante: los que falten ya se buscan aparte. Falta ver si los lectores aprueban (en esos 3 coincidieron en uno) y qué precisión sale por fuente, que lo trae el informe mensual ([runbook](runbooks/clasificador-ti.md#ver-cómo-va)). Medir también si `tech_signal_merge` corrige ya algo: con cero correcciones durante una semana (la consulta está en `scheduler/pipeline_runs.py`) se retira el paso.
- **Área:** services/tech_signal.py, config/keywords.py, api/routes/licitaciones/analitica.py, services/muestra_tecnologias.py
- **Problema:** el detalle enseñaba demasiadas etiquetas de tecnología. Las reglas nuevas están en «Cuántas etiquetas lleva una licitación» de [taxonomia-tecnologica.md](taxonomia-tecnologica.md); falta saber si las que quedan aciertan.
- **Medido el 2026-11-01 (tercer recálculo):** el detalle queda en **1,20** etiquetas de media (eran 13,8 el 2026-10-30) y `ml_tecnologias`, lo que filtran el Radar y la analítica, en **0,63** (era 0,81); en la muestra, 91 de 100 licitaciones llevan una sola etiqueta. Las señales de pliego que quedan salen de pliegos técnicos de software con vocabulario propio (ciberseguridad, copias de seguridad, APIs); si son de más lo dirá la revisión.
- **Pendiente de los votos de los lectores (2027-01-01):** `ADMIN_ELECTRONICA` sale de más por los pliegos: la sostienen como términos firmes «interoperabilidad», «administración electrónica» y «administración digital», que acertaron 3 de 5, 5 de 9 y 4 de 9 en la primera semana. Pasarlas a `KEYWORDS_DE_TRAMITACION`, con «tramitación electrónica» y sus formas cooficiales, quitaría 146 de 176 señales de pliego en las abiertas; de las 99 con el anuncio leído por el LLM, 80 no la anuncian y 19 conservarían la etiqueta. Cambia la versión del diccionario, así que vuelve a puntuar todos los pliegos. Decidir cuando una pareja apruebe su control. `DESARROLLO` no se toca: quitar «aplicación web», «api rest» o «devops» solo bajaría 48 de 206, y 15 de las 35 leídas sí lo anuncian.
- **Decidido:** el vocabulario de tramitación (`KEYWORDS_DE_TRAMITACION`: firma, licitación y factura electrónica, ENS…, también en catalán) es ambiguo solo en los pliegos y sigue contando en el título. Una etiqueta de un tier ML solo se sirve con una keyword suya o CPV 48/72 (`TechnologyClassifier._corroborar`), porque el modelo extrapolaba CLOUD_INFRA a la CPV 32.
- **Acceptance criteria:**
  - Trece semanas de muestra con el control aprobado y la precisión por fuente anotada. Si la de `pliego` sigue baja con las palabras que fallan ya apagadas, el problema no son las palabras sueltas: revisar cuántas hacen falta en `score_documents`.
- **Files de partida:** [services/muestra_tecnologias.py](../services/muestra_tecnologias.py), [services/tech_signal.py](../services/tech_signal.py), [config/keywords.py](../config/keywords.py)
- **Riesgo:** medio — las reglas cambian lo que se guarda: menos etiquetas por fila y algún verdadero positivo perdido (el golden de PLACSP pierde `DATOS_IA` en «Consultoría SAP BW … cuadro de mando»).

### [P2] [Rendimiento 2026-10] Lo que quedó de la revisión de rendimiento y código
- **Estado actual (2026-12-30):** `código` — Que `services/entity_resolution.py` no recargue las cachés en cada lote. Las fichas que un NIF enmascarado o de relleno juntó (13.263 el 2026-12-30) las separa sola la pasada nocturna en cuanto `v234` esté aplicada ([empresas-dudosas.md](runbooks/empresas-dudosas.md#separar-las-fichas-mezcladas)).
- **Área:** services/entity_resolution.py, services/deadline_reminders.py, db/repositories/
- **Problema:** lo que la revisión del 2026-10-26 dejó abierto y sigue así:
  - **Cachés de `entity_resolution`:** recarga todos los alias y NIF cada 5.000 filas. Llevarlas entre lotes puede enlazar a una empresa que otro proceso fusionó entre medias. Se nota en los backfills, no a diario: menos de 400 búsquedas al mes en diciembre.
  - **NIF normalizado:** `db/` tiene dos normalizaciones SQL distintas (`db/sql_fragments.py` quita todo lo que no es alfanumérico; `db/repositories/competencia_esperada.py` y `competitor_identity.py`, solo espacios, puntos y guiones).
  - **`deadline_reminders` escribe evento a evento:** las lecturas ya van por lote, pero `_emitir` abre una escritura por aviso nuevo. Cada uno lleva tipo, título y organización propios, así que agruparlos pide una escritura por lotes más general que `insert_user_notifications`.
  - **Empresas mezcladas:** el resolutor ya no casa por un NIF de relleno (`0`, `N/A`, ceros, nueves) ni enmascarado (`*****0413**`), pero lo ya fundido no se parte solo. Medido el 2026-12-01: 132 adjudicaciones con NIF de relleno y 14.239 (el 11 % de las que traen NIF) con NIF enmascarado.
- **Descartado:** pasar a `NOT EXISTS` el `NOT IN` de duplicados de `db/sql_fragments.py`, porque el 2026-12-01 seguía siendo *hashed SubPlan* en los cuatro planes mirados con `EXPLAIN`. Quedan a propósito dos `datetime.fromisoformat` en línea: `db/nucleo_tipado.py` (offsets cortos de Postgres) y `services/ml/features.py` (necesita un `datetime` naive).
- **Acceptance criteria:** cada viñeta cerrada o convertida en su propio ítem, con la medición o la decisión que la justifica.
- **Files de partida:** [services/entity_resolution.py](../services/entity_resolution.py), [services/deadline_reminders.py](../services/deadline_reminders.py), [db/sql_fragments.py](../db/sql_fragments.py)
- **Riesgo:** medio — casi todo toca la ingesta o el dato publicado.

### [P1] Analítica: encender el techo de sentencia
- **Estado actual (2027-01-01):** `medir` — Mercado ya no lanza agregaciones filtradas: lee la foto diaria de `GET /analytics/mercado`. Queda el techo de sentencia. Medir: la distribución de duraciones de `/analytics` y `/competitive`. Con ella, el valor va como defecto de `API_ANALYTICS_STATEMENT_TIMEOUT_MS` en `config/settings_api.py`; hasta entonces sigue en 0 (apagado), porque ningún documento trae un valor medido. Ojo: la variable ya existe en Render, con un valor que desde aquí no se lee, y manda sobre el defecto.
- **Área:** config/settings_api.py (`API_ANALYTICS_STATEMENT_TIMEOUT_MS`), variables de Render
- **Problema:** el mecanismo existe (`api/techo_analitica.py`, `db.connection.techo_de_sentencia`) pero nace apagado: no se sabe cuántas agregaciones filtradas tardan hoy entre 15 y 30 s y pasarían a fallar. Una consulta cancelada ya no se reintenta (503 `query-timeout`), así que encenderlo no multiplica la carga.
- **Acceptance criteria:**
  - Distribución de duraciones de las consultas de `/analytics` y `/competitive` medida con `pg_stat_statements`, anotada con fecha. `http_request_duration_seconds` por ruta solo sirve desde el último arranque de la API: no hay Prometheus que lo guarde (2026-12-30).
  - El valor elegido como defecto del setting, con el motivo, y la variable de Render retirada.
- **Riesgo:** medio — un techo corto convierte consultas lentas en errores.

### [P2] `render.yaml` no gobierna el servicio que corre en producción
- **Estado actual (2026-12-30):** `propietario` — **Aplazado por el propietario ese día**: lo que protegía ya está puesto a mano (`autoDeploy` apagado desde el 2026-10-18, `healthCheckPath` `/api/v1/health/live` desde el 2026-12-30). Se retoma al crear la observabilidad de pago o un worker. Antes de vincular hay que igualar el nombre: el servicio real se llama `TenderFlow` y `render.yaml` declara `tenderflow-api`, así que lo previsible es que Render cree una segunda API en vez de adoptar la que hay, además de `tenderflow-prometheus`, `tenderflow-alertmanager` y `tenderflow-grafana`, que no existen.
- **Área:** render.yaml, Render Dashboard (acción del usuario)
- **Problema:** el servicio de producción (`TenderFlow`, `srv-d8dq7df40ujc73cur9q0`) se creó a mano por el dashboard y nunca se vinculó al Blueprint: editar `render.yaml` no cambia nada y leerlo induce a error.
- **Decisión (2026-09-06, D4):** se vincula el Blueprint y manda `render.yaml`, con `autoDeploy: false` y `deploy.yml` como único disparador, porque es la única opción que conserva CI como gate.
- **Acceptance criteria (todo acción del propietario; el checklist paso a paso está en la cabecera de `render.yaml`):**
  - Blueprint vinculado, con `autoDeploy` todavía apagado y `plan: standard` en el servicio real (comprobar con `get_service`: `updatedAt` cambia al guardar); la cabecera de `render.yaml` anota la fecha de verificación.
  - `healthCheckPath` visto actuar: el primer deploy que no arranque deja sirviendo al anterior.
  - Un push a `master` produce exactamente un deploy, observado siete días.
- **Files de partida:** [render.yaml](../render.yaml), [.github/workflows/deploy.yml](../.github/workflows/deploy.yml)
- **Relación:** comparte superficie con el P3 de staging; si se toca el servicio, conviene decidir ambos a la vez.
- **Riesgo:** bajo-medio — vincular un Blueprint a un servicio existente puede recrearlo, y crearía además los servicios de pago que declara y no existen; hacerlo en ventana y con el healthcheck decidido de antemano.
- **Historial:** IDs de deploy y cronología del 2026-10-15 al 10-18 en `git show 1e2aef2:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P2] Migrar `licitaciones.importe` de `real` a `double precision`
- **Estado actual (2026-12-30):** `código` — El tipo ya es `double precision` en producción (`v156`, 2026-11-06). El ruido que dejó (unas 15.500 de 16.484 filas de historial con solo `importe` cambiado, 2026-12-01) lo borra por trozos el reproceso nocturno `historial-importe`, con diario para deshacer ([runbook](runbooks/reprocesos.md#reparaciones-protegidas)). Cuando termine: pasar los lectores del historial a `FLOAT_REL_TOL` (el `shortcut:` de `shared/numeric.py`).
- **Área:** services/reparaciones_datos.py, shared/numeric.py, services/{avisos,cambios_pliego,contract_events}.py
- **Problema:** mientras la columna fue `real`, cada reingesta de un expediente intacto guardaba un falso «importe cambió». `db/upsert.py` ya compara la fila viva con `FLOAT_REL_TOL = 1e-7`, pero los lectores del historial siguen con `FLOAT_REL_TOL_HISTORIAL = 1e-5` por esas filas, y así no ven cambios reales por debajo del 0,001 % (10 € en 1 M€).
- **Acceptance criteria:**
  - Borradas las filas de `licitaciones_history` con `changed_fields='importe'` cuyo snapshot no difiere del valor actual más allá de la tolerancia, y los `contrato_eventos` de tipo `modificacion` derivados de ellas.
  - Retirada `FLOAT_REL_TOL_HISTORIAL`, solo después de la limpieza.
- **Decidido:** la columna sombra `importe_num numeric(14,2)` (`v133`) se conserva, porque las filas antiguas guardan el redondeo de `real` hasta su reingesta; retirarla es decisión aparte. Las lecturas se mueven a ella solas, con la flag `nucleo_tipado_lectura` ([runbook](runbooks/nucleo-tipado-ventana.md)).
- **Files de partida:** [services/reparaciones_datos.py](../services/reparaciones_datos.py), [shared/numeric.py](../shared/numeric.py), [services/contract_events.py](../services/contract_events.py)
- **Riesgo:** bajo — queda cambiar una tolerancia; antes de tiempo, las filas de ruido volverían a salir como cambios.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P2] Modelo de baja por lote
- **Estado actual (2027-01-01):** `medir` — Código hecho; `ML_BAJA_POR_LOTE` sigue apagado porque la mejora medida no se distingue del ruido. Con el backtest del repo sobre 4.365 lotes de 1.597 expedientes, el modelo por lote se equivoca 0,5 puntos menos (12,8 frente a 13,3 con corte a 6 meses, 440 lotes), con un error de 0,36 al agrupar por expediente; con cortes a 4 y 9 meses sale igual. Es un análisis aparte: dio por buena la base de los lotes cuya suma es la del expediente (±0,1 %). En la BD casi ninguno la tiene acreditada (13 de 1.775 expedientes de varios lotes adjudicados desde 2024), así que `scripts/comparar_baja_por_lote.py` aún no tiene con qué comparar. Repetirlo cuando `relectura-placsp` ([reprocesos](runbooks/reprocesos.md)) haya releído los ZIP, que traen la base de cada lote. Los de `placsp_agregadas` seguirán sin ella: ese feed no publica importe por lote.
- **Área:** services/ml, api/routes/predicciones.py
- **Problema:** el modelo servido predice la baja **agregada por expediente**, pero el lote es la unidad sobre la que se puja: en un expediente de 30 lotes, una sola cifra es menos accionable que 30.
- **Acceptance criteria:** `mae_p50` por lote comparado con el agregado sobre los mismos lotes. Si no mejora, se documenta y se queda el agregado; si mejora, se entrena `baja_model_lote` (`score_predicciones.py --model baja --por-lote --train`) y se enciende el flag.
- **Decidido:** la identidad del lote es `lote_numero`, no `lote_id`, que se renumera en cada reingesta (`v140`).
- **Files de partida:** [scripts/comparar_baja_por_lote.py](../scripts/comparar_baja_por_lote.py), [services/ml/calibration.py](../services/ml/calibration.py), [api/routes/predicciones.py](../api/routes/predicciones.py)
- **Riesgo:** bajo — lo que queda es medir y encender un flag; el desglose `lotes` de la API es aditivo.

### [P2] Ficha del pliego: que cubra lo abierto
- **Estado actual (2027-01-02):** `mixto` — El gasto de IA consta ya en Postgres (`gasto_ia_diario`), así que el lote lee hasta 100 fichas por noche, 4 a la vez, sin esperar a los secrets de Redis; las de más son solo abiertas (`PLIEGO_FACTS_EXTRA`, `PLIEGO_FACTS_HILOS`) y van primero las que no tienen ninguna. Medido el 2027-01-02, antes de ese cambio, en plazo, de informática y sin duplicados: 619; 433 con ficha (334 `extracted` y 99 `needs_review`), 19 `failed` y 167 sin ficha (124 con el texto ya extraído). Las `needs_review` no se releen aún: el examen del 2026-12-31 aprobó un solo modelo para fichas y la relectura pide un segundo lector de otra familia ([ADR-046](adr/ADR-046-ficha-del-pliego-sin-a-revisar.md)). Qué trae cada ficha, medido el 2027-01-01: los criterios se leen ya en una llamada aparte, pero solo en las fichas nuevas; de las abiertas sin duplicados, 158 traen los pesos a medias (103 ninguno, 45 menos de 90 puntos y 10 más de 100 sin lotes). De 74 ya releídas el 2027-01-02, 46 quedaron entre 90 y 100 puntos, 17 siguen sin pesos, 9 no llegan a 90 y 2 pasan de 100; otras 7 fallaron por respuesta vacía o por el tope de 360 s y conservan la que tenían. Ese día se encolaron las 47 que quedaban por pedir, detrás de otras 45 (una cada 5 minutos). Terminada la cola, se quitan el job `releer-fichas` y su script. Medir, dos semanas después de desplegar `gasto_ia_diario`: cobertura de lo abierto, cuántas en plazo siguen en `needs_review` o `failed` y la medida semanal contra el anuncio (`calidad_fichas` en `registros_mantenimiento`).
- **Área:** db/repositories/tender_fact_sheets.py, services/calidad_fichas.py, docs/COSTES.md
- **Problema:** parte de lo abierto no tiene ficha, o la tiene a falta de que se revise.
- **Lo que la medida semanal no contesta**, porque el anuncio no publica la fórmula:
  - Si el modelo clasifica bien la temeridad relativa a la media (art. 85 RGLCAP, `umbral_temeridad_sobre`, desde `tender-facts-v10`).
  - Cuántas fichas anteriores a `tender-facts-v9` con `proporcional_inversa` son en realidad `inversa_precio`: hasta reextraerse pueden ser cualquiera de las dos.
- **Acceptance criteria:**
  - Medido, con fecha, el porcentaje de abiertas con ficha.
  - Ninguna ficha en plazo en `needs_review`.
- **Files de partida:** [db/repositories/tender_fact_sheets.py](../db/repositories/tender_fact_sheets.py), [services/calidad_fichas.py](../services/calidad_fichas.py), [docs/COSTES.md](COSTES.md)
- **Riesgo:** bajo — lo que el lote suma a las 25 fichas de siempre para a la mitad del presupuesto de IA del mes ([COSTES](COSTES.md) §5.1).

### [P2] Unificar la selección de páginas de la ficha con el retrieval pgvector
- **Estado actual (2027-01-01):** `mixto` — Para los criterios ya no corre prisa: desde ese día tienen su llamada con páginas propias por términos (`_CRITERIA_TERMS`), y en 90 pliegos lo que se pierde por no elegir la página bajó del 7 % de los pesos al 2 %. El camino pgvector está escrito detrás de `PLIEGO_FACTS_PAGINAS_PGVECTOR` (apagado): la pasada general puntúa cada página con la mejor cercanía de sus chunks a ocho consultas fijas por familia (`_CONSULTAS_FAMILIA`) y cae a los términos si no hay embeddings o la consulta falla; el log `fact_sheet_seleccion` dice qué camino usó. Código: que `extraer_criterios` pueda elegir las páginas por pgvector (hoy va siempre por términos). Medir, después: los pesos oficiales que encuentra con cada camino en los casos de `services/bateria_modelos.py`, sobre una base con embeddings. Código, al final: retirar `_TOPIC_TERMS`/`_TECH_TERMS` si empata o mejora; `_DOC_TERMS` y `_CRITERIA_TERMS` (pasadas dedicadas) siguen por términos.
- **Área:** services/rag/fact_sheet.py, services/rag/context.py
- **Problema:** conviven dos nociones de «texto relevante del pliego»: la ficha puntúa páginas con términos escritos a mano y el chat y el resumen ordenan chunks con pgvector. Son dos selectores que mantener. No se enciende sin medirlo: cambiar qué páginas ve el modelo sin medir la ficha es una regresión silenciosa.
- **Acceptance criteria:** un único camino de selección de contexto de pliegos parametrizado por caso de uso; `_TOPIC_TERMS`/`_TECH_TERMS` retirados; el eval de extracción igual o mejor que el baseline medido.
- **Files de partida:** [services/rag/fact_sheet.py](../services/rag/fact_sheet.py), [services/rag/context.py](../services/rag/context.py), [db/repositories/documentos.py](../db/repositories/documentos.py)
- **Riesgo:** medio — toca el camino que produce el dato más confiable del producto; por eso va detrás del eval.

### [P2] Hay PDFs cuyo texto sale con las tildes cambiadas («Nœmero», «ClÆusula») y nada lo detecta
- **Estado actual (2026-12-01):** `propietario` — El texto está reparado: 176 documentos y 5.617 páginas el 2026-11-03, y los PDF nuevos salen limpios (0 de 3.688 descargados desde el 2026-11-05, medido el 2026-12-01). Queda una decisión del propietario: si se re-extraen las fichas de los expedientes afectados (coste LLM) para recuperar los hechos que perdieron.
- **Área:** shared/letras_cambiadas.py, services/rag/fact_sheet.py
- **Problema:** algunos PDF traían `á→Æ`, `é→Ø`, `ú→œ`, `ñ→æ` e `Í→˝`, y una cita bien escrita no casaba con la página: el hecho se descartaba. En la oportunidad 17 el kit salía sin el DEUC, que el PCAP nombra dos veces. Las citas que sí se guardaron siguen casando; los hechos descartados entonces no vuelven sin re-extraer.
- **Acceptance criteria:** re-extraídas las fichas de los 176 documentos, o escrito aquí por qué no compensa; en los dos casos el ítem se cierra.
- **Si reaparece:** la extracción repara todo PDF nuevo con la huella; el script que reparó lo ya guardado (`scripts/reparar_letras_cambiadas.py`) está retirado y se recupera del historial de git.
- **Files de partida:** [shared/letras_cambiadas.py](../shared/letras_cambiadas.py), [services/rag/fact_sheet.py](../services/rag/fact_sheet.py)
- **Riesgo:** bajo — solo coste de LLM.

### [P2] Los PDFs que genera el producto no declaran idioma y su contenido no está etiquetado (PDF/UA)
- **Estado actual (2026-11-24):** `mixto` — Los tres PDFs (ficha, tabular y guion) ya salen de plantillas Typst compiladas con PDF/UA-1, con idioma y árbol de estructura; lo fija `tests/test_pdf_accesible.py`. Código: validar una muestra de cada plantilla con veraPDF en CI (tocar `ci.yml` pide el OK del propietario). Propietario: mirar los tres PDFs en la vista previa, porque cambia la tipografía (Libertinus en vez de Helvetica).
- **Área:** services/plantillas_pdf/, services/pdf_accesible.py, .github/workflows/ci.yml (con OK)
- **Problema:** quien revende al sector público entrega estos PDFs a administraciones sujetas al RD 1112/2018 y a la EN 301 549. Typst no genera el PDF si la plantilla rompe el estándar, pero ningún validador independiente lo confirma.
- **Acceptance criteria:** veraPDF en verde en CI sobre un PDF de muestra de cada maquetador, y el visto bueno del propietario a los tres.
- **Files de partida:** [services/pdf_accesible.py](../services/pdf_accesible.py), [services/ficha_pdf.py](../services/ficha_pdf.py), [services/pdf_tabular.py](../services/pdf_tabular.py), [services/rag/guion_oferta.py](../services/rag/guion_oferta.py)
- **Riesgo:** bajo.

### [P2] ml-scoring: verificar en producción el arreglo del 2026-09-24 y cerrar sus flecos
- **Estado actual (2027-01-02):** `mixto` — El arreglo está verificado en producción (2026-12-28 y 29): el scoring tarda unos 2 min 20 s, corre una vez por día UTC y no activa versiones peores (sirven `baja_model` v8 y el baseline de retención). Medir: los seis puntos de abajo. Propietario: correr `scripts/audit_retencion.py --resueltos` contra la base real y decidir `ML_RETENCION_EXCLUIR_RESUELTOS`, y dar el OK para mover la publicación de `tecnologias` en `ml-entrenar.yml` al tag fijo.
- **Área:** services/ml/, scheduler/jobs/ml_predicciones.py, .github/workflows/ml-scoring.yml, shared/release_assets.py
- **Problema:** el job rozaba su `timeout-minutes: 20` (1.190 de 1.200 s el 2026-09-20). Eso está resuelto; quedan los flecos que no entraron y lo que solo se ve con el tiempo.
- **Medir:**
  - La fila «Calibración de retención» cuando reúna 100 desenlaces.
  - El gate de retención en el próximo reentreno mensual (`retencion_model` v8–v10 siguen inactivas).
  - La primera versión de baja con `baja_edicion_anterior` y sin el mínimo del 10 %: si se activa, y cuánto gana en los contratos con edición anterior. Medido el 2027-01-02 en 514 servidos: la tienen 111 y mezclarla al 25 % con p50 baja su error de 13,6 a 12,4 puntos.
  - El sesgo de la baja que sirve la v8: el 58 % de las reales queda por encima de p50 y el 15 % por encima de p90 (n=515). Una versión nueva ya no se activa si repite el primero en su validación.
  - Cuándo vuelve la cifra única de baja (`version_con_cifra`: un 10 % mejor que la mediana del segmento al entrenar y en lo medido después). La v8 pasó lo primero (0,1007 frente a 0,1228), pero sobre los contratos que puntúa hoy falla 0,1193 y el fallo del segmento en esos mismos contratos no se guardaba: lo registra el próximo entrenamiento (`mae_baseline_activa`). La vigilancia da 0,1228 frente a 0,1365 con 81 resueltos de los 100 que pide. Mientras, todo enseña el intervalo.
  - Que tras una pasada fallida el job sale `skipped`; aún no ha fallado ninguna.
- **Ya explicado:**
  - El PSI que avisa es `peso_precio_pct` (0,30), porque agregadas y TED no traen el dato.
  - El intervalo ancho de la baja no lo arregla otro modelo. Medido el 2027-01-01 en 6.092 contratos: 12,2 puntos de error con todo lo que se sabe antes del cierre, 13,0 con la media del segmento y 10,1 sabiendo cuántos se presentaron; el p10-p90 mide 38 y 33 puntos. Por eso el precio se da por número de ofertas (`por_competencia` en `escenarios-precio`).
- **Acceptance criteria:**
  - Decidido `ML_RETENCION_EXCLUIR_RESUELTOS` tras auditar una muestra. Está apagado porque la heurística daba por resuelto casi cualquier segmento con actividad, y excluir un contrato lo esconde del orden «score». Desde el 2026-12-26 exige además un título parecido: 44 detectados de 18.545 contratos el 2026-12-29.
  - Publicado el modelo `tecnologias` de `ml-entrenar.yml` en la Release fija `ml-models` en vez de en *latest* (la descarga ya busca en las dos).
- **Files de partida:** [scheduler/jobs/ml_predicciones.py](../scheduler/jobs/ml_predicciones.py), [services/ml/retencion_labels.py](../services/ml/retencion_labels.py), [shared/release_assets.py](../shared/release_assets.py), [.github/workflows/ml-scoring.yml](../.github/workflows/ml-scoring.yml)
- **Riesgo:** bajo: son verificaciones y flecos sin cambio de esquema (la clave de `predicciones_retencion` pasó a v175).
- **Historial:** criterio de activación, versiones descartadas y etiquetas de retención, en [model-rollback.md](runbooks/model-rollback.md#activar-un-modelo-predictivo) y `git show c0dd7e1:docs/IMPROVEMENT_BACKLOG.md` (ítem «`baja_model` v2 y `retencion_model` v1»).

### [P2] [Ola 1 · S8] Documentos: solo se leen PDF con texto y texto plano
- **Estado actual (2026-12-30):** `mixto` — DOCX, OpenDocument, `.xlsx`, ZIP y PDF con texto ya se leen, y la descarga nocturna va en paralelo por plataforma (`PLIEGO_FETCH_HILOS`). Medir: el ritmo real (log `documentos_fetch_aplazados`; simulado, unos 2.700 documentos por noche), si PLACSP vuelve a rechazar y el coste del OCR por página. Propietario: decidir si la imagen de la API lleva OCR. Código, después: un comando que re-extraiga los escaneados que ya tienen binario.
- **Área:** scraper/document_fetcher.py, shared/object_store.py, .github/workflows/pliegos.yml, services/ml/model_artifacts.py
- **Problema:** es el techo real de la ficha del pliego: lo que no se puede leer no existe para el producto. El 2026-12-25 había 168.267 documentos `pending`; 17.856 son enlaces de PLACSP que su cortafuegos no sirve ([runbook](runbooks/documentos-reencolar.md)).
- **Lo que queda:**
  - **OCR:** hoy solo corre en el runner de `pliegos.yml` (`ocrmypdf`). Llevarlo a la imagen de la API es una dependencia de sistema y una decisión de despliegue, y no se amplía sin el coste por página: anotar en [sli-slo.md](sli-slo.md) §7 el `segundos_por_pagina` del log `document_ocr_extracted`.
  - **Escaneados reencolados:** de los 51 que volvieron a `pending` el 2026-11-03, contar cuántos salieron con texto y cuántos en `error` por enlace caducado.
  - **Escaneados con binario:** las filas `sin_texto` con `blob_key` se pueden re-extraer con `reextract_from_blob` sin volver a PLACSP, pero ningún comando las recorre.
  - **DOCX:** el lector propio solo está contrastado con un fixture sintético; medirlo contra DOCX reales de PLACSP.
  - **Sin leer, a propósito por ahora:** XML (349), HTML (237), RTF, `.doc` y RAR (recuento del 2026-10-23).
- **Acceptance criteria:** cada punto anterior medido o decidido. Lo del almacén de binarios está en [ADR-029](adr/ADR-029-almacen-de-objetos.md).
- **Files de partida:** [scraper/document_fetcher.py](../scraper/document_fetcher.py), [scripts/reencolar_documentos_no_soportados.py](../scripts/reencolar_documentos_no_soportados.py)
- **Riesgo:** medio — el coste del OCR por página está sin medir; lo acota el tope de páginas.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

---

### [P2] Encender las fuentes nuevas: contratos menores y plataformas agregadas
- **Estado actual (2026-12-31):** `mixto` — Agregadas está encendida desde el 2026-11-04. Las consultas preliminares se encienden al desplegar el cambio del 2026-12-30, que pone su URL por defecto. Siguen apagados los contratos menores. Medir: la primera pasada de consultas. Propietario, sin que frene nada: para los menores, decidir sobre las personas físicas y ejecutar `make medir-solape`.
- **Área:** scraper/connectors/{placsp_menores,placsp_consultas,placsp_agregadas}.py, [runbooks/fuentes-opcionales.md](runbooks/fuentes-opcionales.md) (cómo se encienden y se comprueban)
- **Problema:** los conectores están escritos y verificados contra las fuentes reales, pero sin su variable no leen nada: el 2026-12-01 no había ninguna fila `CPM` de PLACSP y `placsp_menores` seguía `disabled`.
- **Lo que queda del propietario:**
  - **Contratos menores:** decidir si se guardan los adjudicatarios persona física con NIF y nombre visibles (12 de 241 admitidos; registro de tratamientos) antes de fijar `PLACSP_MENORES_ATOM_URL`.
  - **Solape:** `make medir-solape` contra producción con un `DATABASE_URL` de lectura; el número se anota aquí, con fecha, antes de revisar D16 ([regional-source-coverage.md](regional-source-coverage.md)).
- **Parones de PLACSP, medido el 2026-12-30:**
  - **En origen hay dos.** Cada fichero de la sindicación 643 lleva en el nombre cuándo se generó, y `rel="next"` los encadena: del `…_20261130_201526` se pasa al `…_20261209_211303` y del `…_20261214_201815` al `…_20261222_211033`. En un día normal sale una tanda, entre las 20:00 y las 21:15 de Madrid; tampoco hubo el 13, el 25 y el 26 de diciembre.
  - **Otros días los perdimos nosotros.** Del 26-nov al 1-dic las pasadas paraban en «Preflight de schema» por migraciones sin aplicar (resuelto en #809), y PLACSP sí generó el 27, el 28 y el 30. El 10 y el 11 de diciembre el paso agotó sus 45 minutos sin escribir nada (resuelto en #858).
  - **Daño:** de las 433 convocatorias con plazo publicadas del 1 al 22 de diciembre, 28 llegaron con 3 días o menos para presentarse, 9 de ellas ya vencidas. Leyendo la tanda del 9 a la mañana siguiente habrían sido 15, con 5 vencidas.
  - **Por importe:** TED ya había traído antes 81 de las 107 de 221.000 € o más, 19 de las 116 de 60.000 a 221.000 € y 2 de las 210 menores. De las 331 que solo llegaron por PLACSP, 305 bajan de 221.000 €.
- **Decidido:**
  - Sin segunda vía para PLACSP por ahora. La única por explorar son sus suscripciones oficiales por RSS, con cuenta de empresa: sin comprobar si adelantan al feed en un parón ni si sus condiciones lo permiten (los pasos, en [Acciones del propietario](#acciones-del-propietario)). El buscador y las fichas del portal quedan descartados: su `robots.txt` es `Disallow: /`. El BOE tiene API abierta, pero trae de 0 a 5 licitaciones de TI al día (aproximado, por el título), casi todas estatales. Los dos hosts oficiales sirven el mismo feed, y los ZIP de respaldo no trajeron ninguna alta en los parones.
  - La identidad de un menor lleva el órgano (`placsp_menores:<ID_PLATAFORMA>:<ContractFolderID>`), y la analítica de competidores los excluye.
  - Una consulta no lleva `fecha_limite`: va a «Próximas», no al Radar.
- **Acceptance criteria:**
  - `placsp_consultas` en `success`, con leídas, los cuatro contadores de descarte y los duplicados con otras fuentes anotados aquí (runbook). Punto de partida: en la primera página había 400 consultas y 59 pasaban el filtro (2026-10-31).
  - Menores encendida, o escrito aquí por qué no.
  - Guardados los documentos de la consulta (el `shortcut:` de `placsp_consultas.py`), si las consultas se usan.
- **Riesgo:** medio — volumen nuevo en `adjudicaciones` y `empresas`.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P2] Acuerdos marco y SDA como entidad: reingerir y lo que las fuentes aún no dan
- **Estado actual (2027-01-02):** `mixto` — Licitaciones lista ya los marcos y SDA en los que se puede entrar, con los basados que han generado, y avisa de cada basado nuevo a quien sigue su marco, pero solo de los que su fuente enlaza con él: los de TED y la PSCP. Renovaciones sigue listando solo contratos adjudicados; los marcos y SDA que admiten empresas salen en Licitaciones. Falta el histórico: de los 67 abiertos ese día, ninguno tiene basados enlazados y 19 llevan la cifra de su órgano; los otros 48 dicen «Sin dato». Las pasadas ya marcan marco, SDA, basado o ninguno, y TED y la PSCP enlazan cada basado con su marco. Medido el 2026-12-30: `sistema_contratacion` está vacío en todas las filas `bulk_*`, en 4.098 de 5.604 de TED y en 89.306 de 90.693 de PSCP. Lo pueblan solas las [relecturas de la fuente](runbooks/reprocesos.md#relecturas-de-la-fuente), un mes por noche. Propietario: después de `relectura-pscp`, que dice cuáles son basados, lanzar `python -m scripts.backfill_documentos_pscp --aplicar`, que lee de su ficha a qué marco pertenecen los ya cerrados. Código, si se deciden: el lote del basado y los tres SDA de Navarra de abajo. Medir: la cobertura en TI cuando terminen `relectura-placsp`, `relectura-ted` y `relectura-pscp`.
- **Área:** scraper/connectors/ted.py, scraper/connectors/pscp.py, services/marcos.py, web/src/components/ficha/ficha-marco.tsx
- **Problema:** la etiqueta de procedimiento no recoge los acuerdos marco ni los SDA (2026-11-10, 12 meses de TI: 494 expedientes los nombran en el título y solo 73 llevan el procedimiento `7`). Las fuentes lo publican como dato, pero solo lo tienen las filas escritas desde que se lee.
- **Lo que cada fuente da y lo que no (medido el 2026-11-10):**
  - **PLACSP:** el sistema en casi todas las entradas (9,1 % de las de CPV 48/72 son marco, SDA o basado). **Sin dato:** el enlace al marco, que no se deduce del título, y los admitidos a un SDA.
  - **TED:** el enlace en 257 de 259 basados. Una adjudicación con `dps-usage-lot` no dice si es del sistema o de un contrato específico: 66 avisos quedan sin sistema.
  - **TED, convocatorias marcadas `sda` sin serlo (medido el 2027-01-02):** hay 58 filas con `sda`, todas en `PUB`. Su fila de PLACSP confirma 35 y desmiente una (`basado_sda`); de las otras 22 no dice nada o no existe. Mirados 36 avisos en la API de TED, cinco son o parecen contratos específicos: dos por procedimiento abierto (549939-2026 y 797644-2026), que el conector ya no marca, y tres por el restringido (850531-2026, 749822-2026 y 696250-2026), que solo se distinguen por el título. Los otros dos abiertos (663036-2026 y 744055-2026) sí son sistemas. Reingerir no corrige ninguno: `db/upsert.py` guarda `COALESCE(nuevo, viejo)` y el conector devuelve «sin dato» o, en los restringidos, otra vez `sda`. Se ve en la etiqueta de su ficha y, mientras están en plazo, en la vista «Marcos y SDA»; pasado el plazo no, porque a los de TED no se les supone que sigan vivos.
  - **PSCP:** el sistema en una columna que viene vacía en tres de cada cuatro filas: eso es «la fuente no lo dice», no «ninguno», así que ese vacío no se llena con la reingesta. El enlace va en el JSON de cada fase (`expedientIdReferencia`) y lo lee la pasada de documentos. Muestra del 2026-12-31: 24 de 26 basados lo traen, 11 de los 12 marcos que citan están en la base y ningún agregado (`AGR`, 6 de 6) lo da. En el dataset hay 1.615 basados con CPV 48/72, adjudicados o resueltos desde 2023, que están en la base sin plazo: es el mínimo de basados que lee el pase, porque no cuenta los que ya lo tienen.
- **Acceptance criteria:**
  - Cobertura de `sistema_contratacion` y `marco_ref` en TI anotada aquí con fecha, cuántos `marco_ref` resuelven a una fila y, con el log `ted_marcos_resueltos`, cuántos UUID se traducen.
  - Un marco que llega por PLACSP y por TED: decidido de qué fila salen sus admitidos cuando el basado cita el aviso de TED.
  - El lote: TED enlaza el basado con el aviso del marco, no con uno de sus lotes, y sus `adjudicaciones` no llevan lote; la ficha da los admitidos del marco entero (19 en el 649072-2024, de dos lotes) y lo dice. Acotarlo pide leer `tender-lot-identifier` y decidir cómo se guarda.
  - Las cinco convocatorias de TED mal marcadas `sda`, sin esa marca: es corregir datos de producción, del propietario, o dejar que el sistema de un aviso reingerido pueda volver a «sin dato».
  - Tres SDA vivos de Navarra siguen fuera de la lista (`8241_EXP 03/25`, `2034_512` y `2034_514`): saber por qué y que entren.
  - Que un SDA vivo con su primera fase pasada salga también donde solo se mira el estado y la fecha límite: `buscar_licitaciones` del MCP con `admite_ofertas`, el filtro «en plazo» del investigador y las señales de reglas de la agenda. El listado público de la API se queda así: su contrato es la fecha que publicó la fuente.
  - Un acuerdo marco del que solo hay parte de los lotes adjudicados: el radar puede dar «no elegible» en sus basados a quien esté admitido en otro lote (`admitidos_de_marcos`). Decidir cuándo la lista está completa.
  - Una organización admitida como miembro de una UTE: comprobar si la identidad fiscal la reconoce, porque de eso depende que «no está entre los admitidos» sea cierto.
  - TED: un aviso real con varios adjudicatarios y `winner-identifier` para comprobar el emparejado por posición, que hoy solo se prueba con datos sintéticos, y qué pasa si `winner-name` reparte nombres entre idiomas.
- **Files de partida:** [shared/sistema_contratacion.py](../shared/sistema_contratacion.py), [services/marcos.py](../services/marcos.py), [scraper/connectors/ted.py](../scraper/connectors/ted.py), [scraper/connectors/pscp.py](../scraper/connectors/pscp.py), [tests/test_escenario_marcos.py](../tests/test_escenario_marcos.py)
- **Riesgo:** medio — TED guarda ahora todos los adjudicatarios de un aviso (antes uno, con el importe entero): cambian sus filas de `adjudicaciones` al reingerir.

### [P2] Medir la cobertura de las condiciones oficiales de CODICE y verificar sus nombres
- **Estado actual (2026-12-30):** `mixto` — Cobertura medida, nombres verificados y parser corregido. Propietario: decidir el caso 20. La reingesta por ZIP se hizo del 2026-10-31 al 2026-11-01, sin los cambios del parser del 2026-11-14; la repite sola `relectura-placsp`, un mes por noche. Medir, cuando termine: los campos vacíos de las tres familias, contando filas en la base, porque ningún Prometheus guarda `parser_field_null_total` (comprobado el 2026-12-30).
- **Área:** scraper/codice_parser.py, scripts/medir_terminos_codice.py
- **Medido el 2026-10-24:** bloque presente en el ATOM vivo (3.903 entradas) y en el ZIP de 2026-09 (95.910): criterios 94,2 / 88,4 %, garantías 53,4 / 54,0 %, solvencia técnica 67,2 / 64,5 %, económica 66,5 / 64,1 % y clasificación 6,0 / 6,5 %. Producción era coherente con el feed. Las fases de adjudicación y resolución también publican el bloque, así que el histórico se rellena desde los ZIP mensuales.
- **Lo que queda:**
  - **Reingesta:** la hace `relectura-placsp` ([runbook](runbooks/reprocesos.md#relecturas-de-la-fuente)). Corrige las filas anteriores al 2026-11-14 con una región o una CCAA como `provincia`, y sirve a la vez a los marcos y a las modificaciones de contrato.
  - **Caso 20 del golden:** lotes que publican como presupuesto propio el del expediente entero. Afecta a la baja por lote y es una decisión de modelado.
- **Decidido:** el umbral de la solvencia técnica no se lee, porque la misma cantidad mezcla importes y número de trabajos; guardarlo pediría una columna nueva. Las declaraciones responsables (`SpecificTendererRequirement`) quedan fuera a propósito.
- **Acceptance criteria:** el caso 20 decidido, el histórico reingerido (o escrito aquí por qué no) y los campos vacíos de criterios, garantías y solvencia contados en producción, con fecha.
- **Riesgo:** bajo — solo lectura y parser.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P2] Fijar la convención de la API pública antes de más consumidores: idioma, errores y una sola paginación
- **Estado actual (2026-12-30):** `código` — Parte compatible hecha; el [RFC 2026-11-08](rfc/2026-11-08-rfc-convencion-api-lo-incompatible.md) está aprobado y sin implementar. Código desde el **2027-01-15**: borrar las cuatro operaciones que retira el [RFC 2026-09-06](rfc/2026-09-06-rfc-retirada-endpoints-analitica.md) (`/analytics/compare-periods`, `/analytics/resumen/sankey`, `/analytics/resumen/top` y el listado por offset de `/licitaciones`). Código ya, según el RFC: sobres congelados, catálogo de `type` y tabla de errores generada.
- **Área:** api/routes/*, api/errors.py, scripts/check_api_convencion.py, docs/api-design.md
- **Problema:** la API tiene claves para terceros (CU-14), así que la superficie es contrato: cada consumidor externo nuevo hace más caro cambiarla. La convención está escrita en [api-design.md](api-design.md) y el ratchet `make check-api-convencion` impide salidas nuevas; lo heredado que la incumple es incompatible y va por el RFC.
- **Lo que decide el RFC 2026-11-08:**
  - Los sobres congelados heredan de `Pagina[T]` sin cambiar lo que viaja, y el cursor queda como segunda forma aceptada.
  - Un catálogo cerrado de `type`, empezando por partir el 429 en `rate-limit-exceeded`, `budget-exhausted` y `quota-exceeded`.
  - Ningún renombre de idioma en `/api/v1`, y el 503 del readiness como excepción aceptada.
- **Descartado:** un ratchet que cuente `HTTPException(` con cadena literal, porque es la forma sancionada de lanzar un error; solo tendría sentido cuando exista el catálogo de `type`.
- **Acceptance criteria:**
  - Retiradas las cuatro operaciones desde el 2027-01-15.
  - RFC 2026-11-08 implementado, con `PAGINACION_CONGELADA` (10 entradas) en una. El sitemap va por el [RFC 2026-11-06](rfc/2026-11-06-rfc-offset-publico.md).
  - Tabla de códigos de error de `docs/api-design.md` generada desde `api/errors.py`.
- **Files de partida:** [api/errors.py](../api/errors.py), [api/routes/licitaciones/listado.py](../api/routes/licitaciones/listado.py), [scripts/smoke_prod.py](../scripts/smoke_prod.py), [scripts/check_api_convencion.py](../scripts/check_api_convencion.py)
- **Riesgo:** alto — rompe a los consumidores de la API; por eso va por RFC y con periodo de alias.

### [P2] La telemetría de producto: medir el uso por espacio antes de la siguiente ola
- **Estado actual (2027-01-01):** `mixto` — Los eventos de producto y los correos enviados ya se guardan, en totales por día (`uso_diario`). Medir, cuando haya 30 días guardados: el uso por espacio y por vista, y qué parte de los correos se abre. Propietario: decidir las 33 operaciones sin consumidor en el repo y los campos que ninguna pantalla lee. Las llamadas a cada operación de la API siguen sin guardarse: en Render no existe ningún Prometheus (comprobado el 2026-12-30).
- **Lo que ya se sabe, por la base (del 2026-11-01 al 2026-12-01):** 13 usuarios, 7 con sesión, y 27 oportunidades en 4 de 16 organizaciones (22 de una sola, que retiró 16). El 92 % del `audit_log` es del MCP.
- **Área:** web/src/lib/analytics.ts, web/src/components/layout/*, web/src/hooks/*, docs/UX_AUDIT.md
- **Problema:** las decisiones de retirar o fusionar superficies se toman sin dato de uso. Cada evento de producto llega a `POST /telemetria/eventos`, que lo suma al día en `uso_diario`; cada petición, a `http_requests_total`, que se pierde al reiniciar. De antes solo hay las páginas vistas por ruta de Vercel, con las que está hecha la [línea base](UX_AUDIT.md#uso-real-por-ruta-pageviews-de-vercel-2026-09-25-a-2026-10-25).
- **Lo que queda del propietario:**
  - **Llamadas por operación:** crear Prometheus (declarado en `render.yaml`, con coste; checklist en [observability-alerts.md](runbooks/observability-alerts.md)) o decidir sin ese dato.
  - **Las 33 operaciones sin consumidor en el repo** (3 del contrato público): cada una se queda, se fusiona o se retira; las públicas, por RFC. Siete son las que pintaban el Mercado anterior al 2027-01-01: `/analytics/trends`, `/analytics/trends-cpv`, `/analytics/forecast/volume`, `/analytics/geography`, `/analytics/tecnologias`, `/analytics/tecnologias/detail` y `/analytics/resumen/timeline`. Con ellas se irían sus precálculos diarios, que siguen corriendo (`scheduler/kpi_precompute.py`); la exportación usa los servicios de geografía y de tecnologías, que se quedan. Están en `api/superficie_congelada.txt` y su criterio en [UX_AUDIT.md](UX_AUDIT.md#operaciones-de-la-api-sin-consumidor-en-el-repo-2026-12-01). El `audit_log` solo confirma 0 llamadas en 30 días a `logout-all`; de las lecturas no dice nada.
  - **Campos sin lector desde que el Resumen es un mapa (2026-12-31):** `calientes`, `importe_p75`, `vencen_48h` y `total_activas` de `GET /analytics/resumen/hoy`, que ya solo pide el humo de producción (`scripts/smoke_prod.py`, por `total_activas`); y `yoy_delta`, `licitaciones_30d` e `importe_30d` de `GET /analytics/overview`, del que la web solo lee `total_licitaciones` e `importe_medio`. Quedan sus tests. Quitarlos pide RFC.
  - Decidir si se congela la superficie nueva y preguntar a las 2 organizaciones que retiran oportunidades por qué lo hacen.
- **Acceptance criteria:**
  - Con 30 días guardados, una tabla en `docs/UX_AUDIT.md` con el uso por espacio y por vista, y una decisión escrita por cada uno con menos del 2 %: se queda, se fusiona o se retira. Las consultas están en ese documento.
  - Las operaciones sin ninguna llamada en 30 días (`make inventario-uso ARGS="api --prom-json …"`), en `superficie_congelada.txt` como candidatas a encoger.
  - Decidido si se mide la superficie pública: sin sesión no se manda ningún evento a la API.
- **Files de partida:** [web/src/lib/analytics.ts](../web/src/lib/analytics.ts), [scripts/inventario_uso.py](../scripts/inventario_uso.py), [shared/eventos_producto.py](../shared/eventos_producto.py), [api/superficie_congelada.txt](../api/superficie_congelada.txt)
- **Riesgo:** bajo — telemetría categórica sin identificadores; el filtro del módulo ya la acota.

### [P2] Quién se presentó: los portales que faltan y la primera medida
- **Estado actual (2027-01-02):** `medir` — Se lee quién se presentó, con sus puntos y su oferta, en todo el mercado (CU-63): de la ficha de la PSCP, Euskadi y Andalucía en cada pasada y con el reproceso `buscar-actas` para lo ya adjudicado; y del acta en PDF, de noche y con tope (`PLIEGO_ACTAS_BATCH`, `PLIEGO_ACTAS_EXTRA`). Falta medir la primera semana: los recuentos de abajo. PLACSP sigue sin dejar descargar las 7.334 actas que hay guardadas (enlace `/wps/wcm/`, [runbook](runbooks/documentos-reencolar.md#lo-que-placsp-no-deja-descargar)).
- **Área:** scraper/actas_plataforma.py, services/puntuaciones_acta.py, db/repositories/puntuaciones_acta.py
- **Problema:** de los 24.400 expedientes adjudicados con más de una oferta, 16.400 son de PLACSP y solo 1.321 traen acta (2027-01-02).
- **Acceptance criteria:**
  - Anotado aquí, por fuente: cuántos adjudicados con más de una oferta tienen licitadores leídos, cuántas actas salen `ok`, `sin_tabla` y `error`, y el coste por acta.
- **Alcance pendiente, a decidir con esa medida:**
  - **Portales que no se leen:** Madrid (su `robots.txt` prohíbe `/medias/`, donde cuelga las actas), Galicia (prohíbe todo) y Navarra (sin estudiar). Se respeta: harían falta acuerdos o datos abiertos.
  - **Actas publicadas tarde:** la ficha de un portal se pide una vez; la que aún no traía licitadores no se vuelve a mirar hasta que se suba `EXTRACTION_VERSION`.
  - **Actas en PDF de la PSCP:** su `robots.txt` pide no descargar de 07:00 a 18:00 UTC y `pliegos.yml` corre a las 09:37, así que no se leen; sus licitadores salen de la ficha. Para leerlas hay que bajarlas en la pasada de tarde, o mover la fase.
  - **Leer a demanda:** no hay botón para pedir ya el acta de un expediente concreto.
  - **Las que perdió una UTE** no cuentan para sus miembros.
  - **Actas con nombre opaco:** la lectura baja 3 actas por expediente y el orden (`prioridad_de_acta`) sale del nombre del fichero, porque el parser no guarda el código CODICE (12 = acta de la mesa).
  - **OCR de actas escaneadas:** terminan en `sin_tabla` con el motivo «El acta no tiene texto extraíble (escaneada); falta OCR». Es el mismo límite que los pliegos (ver «[Ola 1 · S8]»), así que se resuelve con él.
- **Files de partida:** [scraper/actas_plataforma.py](../scraper/actas_plataforma.py), [services/puntuaciones_acta.py](../services/puntuaciones_acta.py), [db/repositories/puntuaciones_acta.py](../db/repositories/puntuaciones_acta.py), [web/src/components/pursuits/puntuaciones-acta.tsx](../web/src/components/pursuits/puntuaciones-acta.tsx)
- **Riesgo:** bajo — cada punto es independiente.

### [P3] Lo que un contrato acaba costando, por órgano: no se puede medir con `contrato_eventos`
- **Estado actual (2026-12-30):** `medir` — Construido (CU-38): la tabla `contrato_modificaciones` se llena con lo que publican PLACSP y TED, y la ficha enseña las modificaciones, el coste final frente al adjudicado y la mediana del órgano desde 10 contratos. Tiene 870 filas de las pasadas diarias (430 de PLACSP y 440 de TED, 2026-12-30); el histórico lo traen solas `relectura-placsp` y `relectura-ted`, un mes por noche ([runbook](runbooks/reprocesos.md#relecturas-de-la-fuente)). Las 471 filas `ted:` de avisos `can-modif` guardadas como licitación las saca del radar `avisos-modificacion`, cuando acabe la de TED. Medir entonces: los tres recuentos de abajo.
- **Área:** scraper/codice_parser.py, scraper/connectors/ted.py
- **Problema:** sin el histórico, casi ningún órgano llega a la muestra mínima. Descartado calcularlo con `contrato_eventos`: son diferencias entre capturas (623 de 1.376 «modificaciones» de importe en TI eran bajadas), no modificaciones de los art. 203-205 LCSP.
- **Cobertura en la fuente (2026-11-10):** en PLACSP, 2.096 de 61.638 entradas del ZIP de 2026-10 traen el bloque, con importe en el 81,7 % y motivo en el 75,8 %. En TED hay 1.489 avisos de España en CPV 48, 72 y 32 en 24 meses, todos con motivo; su importe (BT-720) repite el del original, así que se guarda como «valor publicado» y no se compara.
- **Límites conocidos:** una entrada de PLACSP sin bloques no borra los que había, una modificación publicada en las dos fuentes sale dos veces en la ficha, y la variación incluye las prórrogas que el órgano publica como modificación.
- **Acceptance criteria:** histórico reingerido y anotado aquí, con fecha, cuántas modificaciones TI hay por fuente, cuántas de TED quedan sin enlazar con su expediente y cuántos órganos pasan de la muestra mínima.
- **Files de partida:** [scraper/codice_parser.py](../scraper/codice_parser.py), [scraper/connectors/ted.py](../scraper/connectors/ted.py), [runbooks/reingesta-unica-placsp.md](runbooks/reingesta-unica-placsp.md)
- **Riesgo:** medio — la reingesta toca todo el histórico.

### [P2] Medir el emparejado de segundas convocatorias cuando acaben las relecturas
- **Estado actual (2027-01-02):** `medir` — Construido (CU-65), nunca corrido en producción. Solo se pudo ensayar en SQL con lo que ya consta: 330 parejas con las anuladas, 11 de ellas entre fuentes distintas. Los desiertos no se guardaban; los traen `relectura-placsp`, `relectura-ted` y `relectura-pscp` ([runbook](runbooks/reprocesos.md#relecturas-de-la-fuente)). Medir cuando acaben los cinco puntos de abajo.
- **Área:** db/repositories/relanzamientos.py, services/{relanzamientos,watchlist_rules}.py
- **Problema:** la pareja se deduce por órgano, título y presupuesto. En el ensayo, «resuelta sin adjudicación» hacía de desierta: 330 parejas con las anuladas más 681 con esas. De 161 leídas una a una (114 y 47), 1 era falsa; con los desiertos de verdad no se sabe.
- **Acceptance criteria**, anotados aquí con fecha:
  - Filas de `resultados_sin_adjudicar` por fuente y motivo, y parejas de `relanzamientos` por fuente de cada lado.
  - 50 parejas leídas a mano, con todas las que cruzan fuentes: más de un 5 % falsas pide apretar `services.relanzamientos.misma_compra`.
  - Parejas que se pierden porque otra fuente publica la anterior sin decir su resultado (0 en 1.010, anuladas y resueltas juntas, el 2027-01-02) o porque la nueva salió antes de acabar el plazo viejo (1).
  - Cuántas nuevas entraron más de dos días antes de constar el desierto: a esas la regla «solo las que parece que vuelven a salir» las cuenta y no las avisa.
  - Lo que tarda `candidatas()` (unos 4 s el ensayo con las anuladas; la aplicación corta a los 30 s).
- **Files de partida:** [db/repositories/relanzamientos.py](../db/repositories/relanzamientos.py), [services/relanzamientos.py](../services/relanzamientos.py)
- **Riesgo:** bajo — solo lectura.

### [P2] Harness de agentes: entorno cloud sin producción y allow-list (acción del propietario)
- **Estado actual (2026-12-30):** `medir` — El entorno cloud «Tenderflow» ya no lleva `ENV` ni ninguna variable de producción (leído ese día), y los seis comandos de solo lectura están en `permissions.allow`. Falta comprobarlo en una sesión remota nueva, porque una abierta conserva las variables con las que arrancó: el primer criterio de abajo. Si se cumple, el ítem se borra.
- **Área:** entorno cloud de Claude Code (fuera del repo), .claude/settings.json
- **Problema:** con `ENV=prod` heredada, los tests y los scripts hay que lanzarlos con `env -i`.
- **Acceptance criteria:**
  - Una sesión remota nueva arranca sin el aviso «El entorno de la sesión exporta configuración de la app» y `make test-unit` pasa sin `env -i`.
  - `permissions.allow` incluye `Bash(make gates)`, `Bash(make check-layers)`, `Bash(make check-api-surface)`, `Bash(make check-casos-uso)`, `Bash(make backlog-estado)` y `Bash(python scripts/code_map.py *)`.
- **Files de partida:** [.claude/settings.json](../.claude/settings.json), [.claude/hooks/session_start_contexto.py](../.claude/hooks/session_start_contexto.py)
- **Riesgo:** bajo — son ajustes de configuración.

## P3 — Nice to have

### [P3] Comparar tarifas por perfil entre pliegos: hoy no hay muestra
- **Estado actual (2026-12-01):** `medir` — Volver a contar cuando crezcan las fichas; solo hay código que escribir con 5 pliegos o más por perfil y familia tecnológica. El 2026-12-01, 59 de las 1.107 fichas con datos traían `rate_cards` con `max_rate_eur_hour` numérico (147 perfiles) y ningún par perfil-familia pasaba de 2 pliegos. La familia es `ml_tech_principal` o el primer código de `tecnologia`.
- **Área:** services/rag/fact_sheet.py, services/ml/pricing_scenarios.py
- **Problema:** falta una referencia de mercado del precio por hora («jefe de proyecto SAP: mediana N €/h en M pliegos») y todavía no hay muestra que la sostenga.
- **Acceptance criteria:** con esa muestra, la comparación en `tarifas-presupuesto.tsx` junto a la tarifa del pliego, con su N y «sin datos suficientes» por debajo.
- **Files de partida:** [services/ml/pricing_scenarios.py](../services/ml/pricing_scenarios.py), [web/src/components/pliego/tarifas-presupuesto.tsx](../web/src/components/pliego/tarifas-presupuesto.tsx)
- **Riesgo:** bajo.

### [P3] Referencias a documentos desde Galicia y Euskadi
- **Estado actual (2026-12-31):** `mixto` — Euskadi está resuelto. Propietario: decidir si se pide la ficha de Galicia, que su `robots.txt` excluye. Medir, en Euskadi: las marcas de duplicado contra las agregadas cuando entre una fila vasca, y cuántos avisos se pierden entre pasadas, porque el feed trae como mucho 50 (2,5 h de avisos el día que se midió).
- **Área:** scraper/connectors/{galicia,euskadi}.py
- **Problema:** las licitaciones gallegas entran sin pliegos: 0 de las 30 filas `galicia_rss` tenían documentos el 2026-11-09.
- **Galicia, para decidir:** ni el RSS general ni el de cada concurso enlazan pliegos, y la copia que publica PLACSP agregadas tampoco (0 de 139 filas, frente a 1.872 de 2.502 del resto). La ficha `/licitacion?N=` sí lista PCAP y PPT, pero el `robots.txt` de `contratosdegalicia.gal` es `disallow: /` salvo la portada y cuatro páginas. Leerla choca con la regla que descartó la ficha de PLACSP; ese `disallow` cubre también el RSS que ya se ingiere.
- **Euskadi:** no hace falta pedir sus documentos. El mismo anuncio llega días después por `placsp_agregadas`, que queda como canónica y ya los trae en 616 de sus 682 filas vascas. El 2026-12-01, la primera pasada con el conector corregido leyó 50 avisos y descartó los 50 (menores o sin señal tecnológica; el reparto está en el log).
- **Acceptance criteria:** la decisión sobre Galicia escrita aquí, y las dos medidas de Euskadi anotadas con fecha.
- **Riesgo:** bajo — volumen mínimo y fail-open por licitación.

### [P3] Sacar del radar las celdas «GIS» y lo que entra solo porque lo enlaza TED
- **Estado actual (2027-01-02):** `código` — Sin empezar; medido ese día.
- **Área:** config/keywords, scraper/puerta_tecnologica.py, scraper/connectors/placsp.py
- **Problema:** la regla del CPV principal de otro sector ([ADR-026](adr/ADR-026-caminos-de-lectura-y-precedencia-tecnologica.md)) deja fuera a propósito las divisiones mixtas, y por ahí siguen entrando dos ruidos. Uno: `gis` casa con las celdas blindadas de una subestación (dos contratos con CPV 31682540, 10,4 M€). Otro: las filas con `inclusion_reason = 'referencia_ted'`, que no nombran tecnología y entraron porque su aviso TED lleva un CPV de informática en cualquier posición: 221 filas y 476 M€, 180 de ellas con un CPV que no es de tecnología. Hay alumbrado de València (21 M€) y gestión energética (27 M€) al lado de un centro de atención a usuarios (13 M€), así que cortar por división pierde de las buenas.
- **Acceptance criteria:**
  - `gis` no casa con un CPV de material eléctrico (31), con los dos títulos reales de test.
  - Leídas las 180 filas, una regla escrita que separe las dos clases y cuántas buenas pierde; si no la hay, decirlo en el ADR y cerrar.
- **Files de partida:** [scraper/puerta_tecnologica.py](../scraper/puerta_tecnologica.py), [scraper/connectors/placsp.py](../scraper/connectors/placsp.py)
- **Riesgo:** medio — lo que se corta de más no se ve en ningún sitio.

### [P3] Contar el día de cierre en hora peninsular en el calendario y en Licitaciones
- **Estado actual (2026-12-31):** `código` — Sin empezar.
- **Área:** db/repositories/aggregates/geografia_tendencias.py, db/repositories/licitaciones/{filtros,busqueda}.py, db/repositories/base.py
- **Problema:** `fecha_limite` se guarda en UTC y el calendario de vencimientos (`vencimientos_diarios`, `vencimientos_kpis`) y los filtros `cierre_desde`/`cierre_hasta` de `/detalle` cortan el día sobre ese texto. Lo que cierra entre las 00:00 y la 01:00 peninsular (las 02:00 en verano) cae en el día anterior. La Agenda y las reglas ya usan `dia_plazo_sql`, así que en el Resumen una misma licitación puede ir en un día en su marca y en otro en el recuento.
- **Acceptance criteria:**
  - Un plazo a las 00:30 peninsular sale en su día en el calendario, en sus KPI y en `/detalle`, en invierno y en verano, y el día del calendario sigue contando lo que abre su enlace.
  - Los tres cambian a la vez, y el filtro sigue entrando por el índice de `fecha_limite`: las cotas se mueven a la medianoche peninsular, no la columna.
- **Files de partida:** [db/sql_fragments.py](../db/sql_fragments.py), [db/repositories/aggregates/geografia_tendencias.py](../db/repositories/aggregates/geografia_tendencias.py), [db/repositories/licitaciones/filtros.py](../db/repositories/licitaciones/filtros.py), [services/analytics/vencimientos.py](../services/analytics/vencimientos.py)
- **Riesgo:** medio — el mismo corte lo comparten el listado, el cursor, el export y la búsqueda.

### [P3] Pasar las fechas de `text` a `timestamptz`
- **Estado actual (2026-12-30):** `código` — La fase 1 está en producción: catorce fechas tienen su columna sombra `<columna>_ts`, rellena y sin divergencias (2026-12-30). La lectura se enciende sola, igual que la del núcleo tipado, que mueve también importe y duración: 14 días seguidos sin divergencias (`scheduler/jobs/cambios_solos.py`). Falta más lectores a `instante_sql`, el resto de tablas (con migración) y la fase 2 (con RFC).
- **Área:** db/ (esquema), todo lector de fechas
- **Problema:** 132 columnas de fecha en 74 tablas son `text`, así que cada comparación y cada orden depende de que todos los escritores usen exactamente `now_utc_iso()`. Cuando uno no lo hizo, el fallo fue silencioso: «desde tu última visita» perdía los pliegos del mismo día. Un test impide nuevos `text DEFAULT now()`, pero el tipo sigue sin proteger nada.
- **Lo que falta en la fase 1:**
  - `--verificar` cuenta además los valores «no ISO», que el recuento por SQL no replica y hay que revisar a mano (por ejemplo, años `0021` en `fecha_inicio`).
  - Lectores sin mover: los `MAX()` que devuelven texto a Python y los listados paginados por índice.
  - Las demás tablas del inventario, con la misma receta: columna sombra, escritura dual o trigger, y backfill (`db/fechas_ts.py`).
- **Fase 2 (el corte), por tabla y con RFC previo,** cuando todos sus lectores usen la sombra y su verificación esté en cero:
  1. Los escritores dejan de escribir el texto y la API proyecta la sombra en ISO. psycopg pasa a devolver `datetime`: revisar los `[:10]` y las comparaciones de texto en Python.
  2. Se reconstruyen con `CONCURRENTLY` los índices que viven sobre el texto (`idx_lic_fecha_extraccion`, `idx_adj_fecha`, `idx_hist_externo`, `idx_documentos_status_created`).
  3. Se borran los triggers y la columna de texto, y `<col>_ts` pasa a llamarse `<col>`, con `lock_timeout`.
  - La clave canónica (`periodo_publicacion_sql`) lee `fecha_publicacion` y `fecha_extraccion` en texto hasta que esta fase la mueva explícitamente.
- **Acceptance criteria:** la flag `fechas_ts_lectura` encendida, y cada tabla migrada con la suite en verde antes de pasar a la siguiente.
- **Files de partida:** [db/fechas_ts.py](../db/fechas_ts.py), [scripts/backfill_fechas_ts.py](../scripts/backfill_fechas_ts.py), [db/sql_fragments.py](../db/sql_fragments.py), [docs/database-schema.md](database-schema.md)
- **Riesgo:** alto — la fase 2 es irreversible y cambia el tipo que devuelve psycopg en cientos de lecturas.
- **Historial:** `git show 3691ae7:docs/IMPROVEMENT_BACKLOG.md` (ítem del mismo título).

### [P2] Memoria de la organización: ponerla en producción, decidir sus topes y medir sus citas
- **Estado actual (2026-12-30):** `mixto` — El código está completo y desplegado ([ADR-040](adr/ADR-040-memoria-de-la-organizacion.md), CU-37). Los topes y la cuota son los que lleva el código por defecto (diseño del 2026-12-30): no hay que fijar nada. Propietario: revisar el registro de tratamientos. Medir: la relevancia de las citas y lo que tarda el indexado; el 2026-12-01 aún no había qué medir, porque nadie había subido un adjunto (0 filas en `pursuit_attachments`). Código: OCR de PDF escaneados en la API (pide cambiar la imagen: OK).
- **Área:** services/memoria_organizacion.py, services/pursuit_attachments.py, web/src/components/pursuits
- **Problema:** una organización ya puede permitir, fichero a fichero, que el Investigador y el guion de la oferta citen sus adjuntos, pero no se ha medido con documentos reales si las citas ayudan. Su coste está acotado por defecto en 5 documentos indexados por organización, 5 MiB por documento y 2 GiB de adjuntos ([config/settings_memoria.py](../config/settings_memoria.py)); `MEMORIA_ORG_MAX_DOCUMENTOS=0` apaga el indexado y las citas sin desplegar.
- **Acceptance criteria:**
  - El registro de tratamientos dice si indexar propuestas —que pueden llevar currículos— cambia algo; no se rellena por el propietario.
  - Medido con documentos reales: cuántas citas propias se enseñan por pregunta y cuántas vienen a cuento. El umbral de significado (0,4) y la cobertura mínima por palabras (2 términos) de `services/memoria_organizacion.py` están sin calibrar.
  - Medido lo que tarda un `indexado_adjunto` en el hilo de la cola de la API (extrae el PDF en un proceso hijo) y cuántos documentos quedan sin vectores hasta la pasada nocturna (`memoria_organizacion` en el resultado del job de embeddings).
  - Decidido el OCR en la API junto con el del ítem «[Ola 1 · S8]»: hoy un PDF escaneado no se lee.
- **Files de partida:** [services/memoria_organizacion.py](../services/memoria_organizacion.py), [config/settings_memoria.py](../config/settings_memoria.py), [docs/adr/ADR-040-memoria-de-la-organizacion.md](adr/ADR-040-memoria-de-la-organizacion.md)
- **Riesgo:** medio — es el dato más sensible del producto.

### [P3] Entorno de staging
- **Estado actual (2026-12-30):** `propietario` — En Render solo están la API y `tenderflow-mcp` de producción (2026-12-30). El propietario decide, con su coste, si añade servicio y base de staging y si `deploy.yml` despliega allí primero. La última propuesta (D27, 2026-09, sin cerrar) era un preview por PR solo para la API, sin staging permanente.
- **Área:** render.yaml, infraestructura (acción del usuario)
- **Problema:** el primer entorno donde un cambio se ejecuta contra infraestructura real es producción. `deploy.yml` verifica el despliegue, pero verificar no sustituye a tener dónde probar.
- **Acceptance criteria (decisión del usuario, con coste asociado):**
  - Decidir si se añade un servicio de staging apuntando a una BD de staging, y si `deploy.yml` despliega allí primero.
- **Files de partida:** [render.yaml](../render.yaml), [.github/workflows/deploy.yml](../.github/workflows/deploy.yml)
- **Riesgo:** bajo técnico, con coste económico — por eso es decisión del usuario.

### [P3] Agrupar la veintena de gates stdlib en un solo target y un solo job
- **Estado actual (2026-11-14):** `propietario` — `make gates` y `make gates-deps` agrupan los gates en CI. Trece corren dos veces: seis con su `tests/test_unit_ratchet_*` (congelados en `POR_LAS_DOS_VIAS` de `tests/test_unit_run_gates.py`) y siete desde otros tests (`check_user_key_ratchet`, `check_requirements_sync`, `check_analytics_unbounded`, `check_job_parity`, `check_contract_fixtures`, `export_openapi` y `check_openapi_contract`). Elegir una vía para cada uno pide borrar tests o tocar `ci.yml`: decide el propietario. Coste de no hacerlo: segundos de CI.
- **Área:** Makefile, .github/workflows/ci.yml, scripts/check_*.py
- **Problema:** los gates ya se agrupan en un solo sitio (`scripts/run_gates.py`); lo que queda es que trece se mantienen y se ejecutan por dos vías.
- **Acceptance criteria:** una sola vía por gate, paso de CI o test, con `POR_LAS_DOS_VIAS` vacía; o escrito aquí que se queda como está, y el ítem se cierra.
- **Files de partida:** [scripts/run_gates.py](../scripts/run_gates.py), [tests/test_unit_run_gates.py](../tests/test_unit_run_gates.py), [.github/workflows/ci.yml](../.github/workflows/ci.yml)
- **Riesgo:** bajo — el único riesgo es dejar un gate fuera, y la lista explícita lo evita.

### [P3] El marco común del dashboard pesa ~850 KB
- **Estado actual (2026-12-31):** `mixto` — Tres de las cuatro rutas grandes están en su objetivo; falta `/equipo`. Propietario: fijar los siguientes objetivos, si los quiere, y con ellos bajar los techos. El analizador ya no corre en CI (con Turbopack subía un artefacto vacío): para mirar qué pesa, `next analyze --output` en local.
- **Área:** web/src/components/layout/*, web/src/components/ui/*
- **Problema:** casi todo lo que carga una ruta es el marco común (453 KB son Next y React).
- **Medido el 2026-12-31:** /detalle 727.203 bytes, /resumen 820.373 (ya con el mapa), /equipo 862.379 (12 KB por encima de su objetivo) y /oportunidades/[id] 841.273.
- **Palancas que quedan, medidas:** sonner (34,5 KB; `toast()` se importa en 68 módulos), los menús y popovers de Radix del marco (~25 KB, si se cargan al usarlos), el editor del ámbito de la barra (~8 KB) y, en la ficha, el Select del kit de presentación.
- **Sin probar:** el tooltip propio que sustituyó al de Radix, con un lector de pantalla.
- **Acceptance criteria:** objetivos nuevos en `web/bundle-budget.json` (o escrito que basta con los actuales).
- **Files de partida:** [web/bundle-budget.json](../web/bundle-budget.json), [web/src/__tests__/first-load-diferido.test.ts](../web/src/__tests__/first-load-diferido.test.ts), [scripts/check_bundle_budget.py](../scripts/check_bundle_budget.py)
- **Riesgo:** bajo.

## Plantilla nueva entrada

```markdown
### [P0|P1|P2|P3] Título corto en imperativo
- **Estado actual (AAAA-MM-DD):** `código` | `propietario` | `medir` | `mixto` — qué queda hoy y quién lo hace (se reescribe al avanzar).
- **Área:** paquete/subárea
- **Problema:** 1-2 frases describiendo qué está mal y por qué importa.
- **Acceptance criteria:**
  - Bullet verificable 1
  - Bullet verificable 2
- **Files de partida:** [path1](../path1), [path2](../path2)
- **Riesgo:** bajo | medio | alto — razón breve.
```
