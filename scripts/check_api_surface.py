#!/usr/bin/env python3
"""Ratchet de superficie: una operación nueva de la API se justifica por escrito.

AGENTS.md §0 pide, antes de añadir una superficie, comprobar que ninguna
existente cubre ya el caso. Era una frase: la API pasó de 154 operaciones
(2026-08-07, el día que se declaró el congelamiento) a 292 (2026-10-10) sin que
nada preguntara por qué hacía falta cada una. Este gate convierte la frase en
un paso del cambio.

Cómo funciona
-------------

* ``api/superficie_congelada.txt`` es la línea base: las operaciones que
  existían al escribir el gate, una por línea (``MÉTODO /ruta``). **No se le
  añaden líneas.** Cuando una operación se retira, su línea se borra y la base
  encoge: es la medida de cuánta superficie heredada queda.
* ``NUEVAS`` (aquí abajo) es el único camino para añadir una operación: su
  clave y un motivo que diga **qué superficie existente se miró y por qué no
  alcanza**. Un motivo vacío o de compromiso falla.
* Una operación que no está en ninguna de las dos falla. Una entrada de
  cualquiera de las dos que ya no existe en la app también: las listas tienen
  que describir la API real.

No es un congelamiento: añadir un endpoint cuesta una línea. Lo que impide es
añadirlo sin haberse hecho la pregunta.

La superficie la calcula ``api.rutas.operaciones`` (anclada en
``app.openapi()``, más las rutas fuera del esquema) con ``ENV=dev`` y
``APP_PROFILE=api``, igual que ``scripts/gen_status.py``: en ``dev`` existe
``/auth/dev-login``, y el perfil ``worker`` solo monta ``health``. Con otro
entorno la lista sería otra.

Uso::

    ENV=dev python scripts/check_api_surface.py           # el gate
    ENV=dev python scripts/check_api_surface.py --list    # operaciones de hoy
    ENV=dev python scripts/check_api_surface.py --count   # solo el número
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_BASE = _ROOT / "api" / "superficie_congelada.txt"

#: Un motivo más corto que esto no puede nombrar una superficie y decir por qué
#: no alcanza. No mide la calidad del motivo —eso es de la revisión—, solo
#: impide el ``"hace falta"``.
MOTIVO_MINIMO = 40

# ── Operaciones añadidas después de la línea base ───────────────────────────
# Formato: ``"MÉTODO /ruta": "qué superficie existente se miró y por qué no
# alcanza"``. Una por línea, en orden alfabético de ruta, para que dos ramas
# que añaden operaciones distintas no choquen al fusionar.
NUEVAS: dict[str, str] = {
    "GET /api/v1/licitaciones/en-plazo": (
        "Se miró GET /licitaciones/cursor, que sirve lo mismo por páginas, sin Score y ordenado "
        "solo por fecha, importe o título; y GET /analytics/scoring, que puntúa los 500 que "
        "caben en su URL o un top-N recortado por el ámbito y sin las columnas del listado. "
        "Repartir, ordenar y agrupar por cualquier columna pide el conjunto entero: sobre una "
        "página serían los repartos de esa página (ADR-014, CU-02)."
    ),
    "GET /api/v1/licitaciones/fuera-de-plazo": (
        "Se miró GET /licitaciones/en-plazo, que va fila a fila y se calcula por persona porque "
        "lleva su Score: con 46.000 cerradas serían 50 MB por cabeza; y GET /licitaciones/cursor, "
        "que las da de 500 en 500 y sin adjudicatario ni baja. Ver las cerradas con los mismos "
        "filtros, recuentos y orden que las abiertas pide el conjunto entero (ADR-014, CU-02)."
    ),
    "GET /api/v1/licitaciones/ids": (
        "Se miró GET /licitaciones/cursor, que da los mismos ids con los mismos filtros, pero de "
        "500 en 500 y con el resumen de cada licitación: un texto que casa con 20.000 cerradas "
        "son 40 peticiones seguidas para quedarse solo con el id (CU-02)."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/cambios-pliego": (
        "Se miró GET /licitaciones/{id}/documentos, que lista las versiones vigentes y las "
        "retiradas pero no su texto ni qué cambió entre ellas; compararlas cuesta CPU y ese "
        "listado se pide en cada ficha. POST /licitaciones/{id}/visita y GET /eventos dicen "
        "que hubo un cambio o un documento nuevo, no cuál; y el comparador de fichas enfrenta "
        "dos expedientes, no dos versiones del mismo pliego (CU-47)."
    ),
    "GET /api/v1/security/csp-violations": (
        "Se miró GET /security/client-errors, que es la vista gemela pero lee client_errors "
        "(errores de JavaScript agregados por huella), no csp_violations; y POST "
        "/security/csp-report, que solo escribe. csp_violations no tenía ninguna ruta de "
        "lectura (backlog P3 «Las violaciones de CSP se guardan y nadie las lee»)."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/licitadores": (
        "Se miró GET /pursuits/{id}, que trae la misma tabla del acta pero exige haber abierto "
        "una oportunidad sobre ese contrato; GET /licitaciones/{id}, cuyos adjudicatarios son "
        "solo quien ganó y cuántas ofertas hubo, y que se pide en cada ficha; y "
        "/competencia-esperada, que estima rivales por segmento. Ninguna dice quién se presentó "
        "a un contrato cualquiera ya adjudicado y quedó fuera (CU-63)."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/marco": (
        "Se miró GET /licitaciones/{id}, que ya trae los adjudicatarios y la duración de "
        "un acuerdo marco, pero fila a fila por lote y sin organización: no puede decir "
        "cuántas empresas distintas están admitidas ni si la tuya es una de ellas, no "
        "lleva los admitidos del marco a la ficha de un contrato basado ni lista los "
        "basados que citan a un marco, y su respuesta se cachea igual para todos. GET /licitaciones/{id}/historial-propio "
        "cuenta lo que ganaste con el órgano y en el CPV, no si estás dentro de este marco; "
        "y /competencia-esperada estima rivales por segmento, cuando en un marco los que "
        "compiten son los admitidos, no una estimación. La ficha gana además el campo "
        "sistema_contratacion, que es lo que decide si se pide esta ruta."
    ),
    "POST /api/v1/me/profile/encaje": (
        "Se miró POST /me/profile/preview, que puntúa el universo de la Bandeja y no lleva lo "
        "cerrado, lo descartado ni lo que está fuera del ámbito, que es justo lo que alguien "
        "echa en falta; y GET /licitaciones/{id}, que no sabe de un perfil sin guardar. Esta "
        "dice por qué una licitación concreta es para ti o no y qué cambio la traería (CU-17)."
    ),
    "GET /api/v1/me/profile/propuesta": (
        "Se miró GET /competitive/empresas/{id}/perfil y GET /empresas/{id}/adjudicaciones: dan "
        "los contratos y sus agregados por CPV y comunidad, no las palabras de sus títulos ni un "
        "rango de importe, y derivarlos en la pantalla sería calcular analítica en el cliente "
        "(CU-17)."
    ),
    "PUT /api/v1/me/notification-preferences/entrega": (
        "Se miró PUT /me/notification-preferences, que recibe una lista de tipo, canal y "
        "frecuencia por organización: la pausa, el relevo y el día y la hora del resumen son de "
        "la persona y se guardan juntos, no por tipo ni por organización. Se leen en el GET que "
        "ya había (CU-19)."
    ),
    "GET /api/v1/me/notification-preferences/repaso": (
        "Se miró GET /notifications/alerts, que lista lo que ya llegó a la campana, y GET "
        "/me/notification-preferences, que son los ajustes: ninguna dice qué habrían mandado "
        "estos ajustes con el perfil de hoy ni en cuántos correos, y contarlo en la pantalla "
        "sería calcular analítica en el cliente (CU-19)."
    ),
    "POST /api/v1/me/notification-preferences/prueba": (
        "Se miró POST /notifications/webhooks/{id}/ping, que prueba un webhook de la "
        "organización: ninguna ruta manda un correo de avisos a petición de quien lo va a "
        "recibir, y sin él no se sabe cómo llega el resumen hasta que llega (CU-19)."
    ),
    "PUT /api/v1/me/notification-preferences/push": (
        "Se miró PUT /me/notification-preferences, que guarda tipo, canal y frecuencia de la "
        "persona: un dispositivo es de una sesión, trae la dirección y las claves de su "
        "navegador, y se da de baja al cerrarla. La clave pública va en el GET que ya había "
        "(CU-62)."
    ),
    "DELETE /api/v1/me/notification-preferences/push": (
        "Se miró PUT /me/notification-preferences, que apaga un tipo de aviso en todas partes: "
        "esto deja de avisar en este dispositivo y en los demás sigue igual (CU-62)."
    ),
    "POST /api/v1/me/notification-preferences/push/prueba": (
        "Se miró POST /me/notification-preferences/prueba, que compone y manda un resumen por "
        "correo de la organización: un push va a un solo dispositivo, no lleva nada del mercado "
        "y su fallo se arregla volviendo a activarlo (CU-62)."
    ),
    "GET /api/v1/me/consultas-recientes": (
        "Se miró GET /saved-filters, que guarda instantáneas del ámbito (comunidades, "
        "tecnologías, fechas) para que otras pantallas las restauren, no frases; y GET "
        "/me/notification-preferences y /me/profile, que son ajustes, no un historial. "
        "Las consultas recientes del Investigador vivían en localStorage y no viajaban "
        "a otro navegador (backlog P3 «El historial de consultas sigue en localStorage»)."
    ),
    "POST /api/v1/me/consultas-recientes": (
        "Se miró POST /search/semantic, que conoce la consulta y a quien la hace, pero "
        "también la llaman «Mostrar más» y las API keys de integraciones: apuntar desde ahí "
        "llenaría el historial de lo que la persona no buscó. POST /saved-filters guarda "
        "vistas con nombre, no un historial con tope. Apuntar es un gesto explícito de la "
        "pantalla cuando la búsqueda responde."
    ),
    "GET /api/v1/investigador/preguntar": (
        "Se miró el motivo «apagado» del POST, que llega cuando la frase ya se envió: la "
        "pantalla tiene que decir antes de escribir si la leerá una IA. GET /feature-flags es "
        "de administración."
    ),
    "POST /api/v1/investigador/criba": (
        "Se miró POST /investigador/preguntar, que da la respuesta y una página de contratos: "
        "colocar un punto por contrato y contar qué quita cada condición son varias consultas "
        "más sobre la misma base, y meterlas ahí haría esperar a la respuesta y la tumbaría si "
        "una se agota. GET /analytics/* no conoce los filtros de la ficha."
    ),
    "POST /api/v1/investigador/exportar": (
        "Se miró GET /exports/download, que baja el corpus con los filtros del listado: no "
        "conoce la ficha (baja, adjudicataria, tarifa, vencimiento, lo que queda en duda) ni "
        "cabe en su URL. POST /investigador/preguntar la conoce, pero da páginas de hasta 100 "
        "y solo 20 dudosos, y cada página repite la consulta entera."
    ),
    "POST /api/v1/investigador/preguntar": (
        "Se miró POST /search/semantic, que busca palabras y solo devuelve contratos: es "
        "contrato público y no cabe en él un ranking, una cifra ni los filtros que la persona "
        "corrige. POST /ask redacta texto a partir de unos documentos, no consulta la base "
        "con filtros."
    ),
    "POST /api/v1/auth/password/change": (
        "Se miró POST /auth/password-reset/confirm, que cambia la contraseña pero exige el "
        "token de un solo uso que llega por correo, no la contraseña actual: quien la "
        "conoce tenía que pedirse un enlace para cambiarla, y ese camino revoca también la "
        "sesión desde la que se hace. PUT /me/profile y PUT /me/notification-preferences no "
        "tocan credenciales. El cambio pide la actual, deja viva la sesión que lo hace y "
        "revoca las demás y las claves de API (backlog, recuperación de contraseña punto 3)."
    ),
    "POST /api/v1/auth/verify-email": (
        "Se miró POST /auth/password-reset/confirm, que consume un token de un solo uso "
        "llegado por correo y fija la contraseña, pero sobre una cuenta que ya existe: "
        "revoca sus sesiones y claves y no deja entrar. La activación del alta (RFC "
        "2026-10-21) vuelve a comprobar la concesión, marca la cuenta verificada, abre "
        "sesión y activa invitaciones. Meterla ahí haría que un mismo endpoint "
        "hiciera dos cosas según qué tabla guardara el token. POST "
        "/organizations/invitations/accept exige sesión, que es justo lo que aún no hay."
    ),
    "GET /api/v1/admin/api-keys": (
        "Se miró GET /me/keys, que lista solo las claves de quien pregunta (WHERE user_id = "
        "el suyo), y GET /admin/users, que lista personas y no credenciales. Ninguna "
        "enseña las claves de otros ni las que no tienen dueño, que es justo lo que hay "
        "que inventariar: 89 activas en producción con user_id nulo y sin expires_at "
        "(backlog, «Inventariar las claves de API sin dueño»)."
    ),
    "DELETE /api/v1/admin/api-keys/{key_id}": (
        "Se miró DELETE /me/keys/{key_id}, que revoca solo una clave propia (el dueño va "
        "en el WHERE), y POST /admin/users/{id}/deactivate, que revoca todas las de una "
        "persona al darla de baja. Una clave sin dueño no la alcanza ninguna de las dos: "
        "no es de nadie que se pueda desactivar ni de quien mira."
    ),
    "GET /api/v1/admin/revision/duplicados": (
        "Se miró GET /empresas/reviews, que lista la cola de identidad de EMPRESAS "
        "(empresa_review_queue), no pares de licitaciones; GET /admin/dlq, que es de "
        "extracciones fallidas de la ingesta; y GET /analytics/quality, que solo cuenta. "
        "Ninguna enseña los pares pending de licitaciones_duplicados con las dos filas "
        "a la vista, que es lo que hace falta para decidir si son el mismo contrato."
    ),
    "POST /api/v1/admin/revision/duplicados/{id_externo:path}/resolver": (
        "Se miró POST /empresas/reviews/{id}, que resuelve la cola de empresas y vincula "
        "adjudicaciones, y POST /admin/dlq/{id}/reintentar, que reencola filas de "
        "ingesta. Ninguna cambia el status de licitaciones_duplicados: hasta ahora un "
        "par pending solo se resolvía desde un test."
    ),
    "GET /api/v1/admin/revision/organos": (
        "Se miró GET /empresas/reviews, que decide identidad de empresas y no de órganos "
        "de contratación, y GET /analytics/quality, que publica solo el tamaño de "
        "organo_review_queue (organos_revision_pendiente). Ninguna lista las grafías "
        "dudosas con su candidato, que es lo que se necesita para decidir la fusión."
    ),
    "POST /api/v1/admin/revision/organos/{revision_id}/resolver": (
        "Se miró POST /empresas/reviews/{id}, que es el mismo patrón para empresas pero "
        "escribe en empresas/empresa_aliases y adjudicaciones, no en organos ni en "
        "licitaciones.organo_id. No existía ninguna función, ni ruta, que resolviera "
        "organo_review_queue: la cola solo crecía."
    ),
    "GET /api/v1/admin/revision/verdad": (
        "Se miró GET /analytics/quality, que mide completitud y frescura pero no aplica "
        "los umbrales calibrados de la auditoría de verdad del dato, y GET /admin/dlq, "
        "que es de la ingesta. scripts/audit_domain_truth.py solo sale por correo y como "
        "artefacto de Actions: sin esta ruta la consola no puede enseñar sus violaciones."
    ),
    "GET /api/v1/admin/revision/reportes": (
        "Se miró GET /analytics/quality, que publica los reportes de dato solo contados "
        "por tipo (reportes_por_tipo), y GET /feedback/queue, que los excluye a propósito. "
        "Ninguna enseña el expediente ni el comentario, y sin ellos un reporte no se "
        "puede atender: el usuario avisaba y nadie podía leer de qué."
    ),
    "POST /api/v1/admin/revision/reportes/{reporte_id}/resolver": (
        "Se miró POST /licitaciones/{id}/reportes, que solo envía el reporte, y los dos "
        "/admin/revision/*/resolver, que escriben en licitaciones_duplicados y en "
        "organo_review_queue. Los reportes los cierra solo el paso reportes_dato; los que "
        "la fuente no deja contrastar, y los que cerró mal, necesitan que una persona "
        "pueda decidirlos, y ninguna ruta cambiaba su estado."
    ),
    "GET /api/v1/admin/auditoria": (
        "Se miró GET /organizations/{id}/audit, que filtra por organización "
        "(resource=org:<id>) y por eso no devuelve cambios de rol, bajas, banderas ni "
        "decisiones de las colas del dato, que no son de ninguna; y GET "
        "/security/audit/verify, que comprueba la cadena de hashes pero no enseña filas."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/checklist": (
        "Se miró GET /pursuits/{id}/checklist, que da el mismo contraste pero exige "
        "haber abierto ya la oportunidad: la ficha lo necesita antes, para decidir si "
        "abrirla, y crear una oportunidad solo para leerlo ensuciaría el embudo. "
        "GET /licitaciones/{id}/condiciones-oficiales trae los requisitos sin "
        "compararlos con la capacidad de la organización."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/dossier.pdf": (
        "Se miró GET /pursuits/{id}/ficha.pdf, el one-pager de una oportunidad: exige "
        "haberla abierto y lleva la decisión ya tomada (etapa, oferta, responsable). El "
        "dossier es el papel de antes, para decidir si se abre, y lleva el checklist y "
        "el historial propio que ese PDF no tiene. Reutiliza su renderizador."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/historial-propio": (
        "Se miró GET /licitaciones/{id}/competencia-esperada, cuyo bloque `propia` da "
        "solo la cuota agregada de un nivel de segmento, y GET /competitive/empresas/"
        "{id}/adjudicaciones, que va por empresa_id (pierde los NIF fuera del maestro) y "
        "no cruza con las oportunidades. Ninguna dice qué ganó la organización con este "
        "órgano y en este CPV ni cómo acabaron sus oportunidades con él."
    ),
    "POST /api/v1/licitaciones/{id_externo:path}/visita": (
        "Se miró GET /analytics/resumen/desde-mi-ultima-visita, que tiene una sola marca "
        "por usuario y solo mira lo seguido: no puede decir qué cambió en una ficha "
        "concreta desde que se abrió por última vez. GET /licitaciones/{id}/eventos da "
        "la historia entera sin marca. Leer y marcar van juntos para que dos pestañas no "
        "compitan por la misma marca."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/condiciones-oficiales": (
        "Se miró GET /licitaciones/{id}/ficha-pliego, que sirve la extracción LLM del "
        "pliego y responde 404 mientras no se ha extraído: meter ahí el dato de PLACSP "
        "mezclaría dos procedencias en un mismo contrato y lo escondería tras ese 404. "
        "GET /licitaciones/{id} (detalle) no lo trae y engordaría la lectura más "
        "caliente de la API con tres tablas que solo pide la pestaña Pliego y el "
        "checklist Go/No-Go."
    ),
    "DELETE /api/v1/me/keys/{key_id}": (
        "Se miró POST /me/keys/rotate, que deja la clave vieja viva durante la gracia "
        "(con 0 días sigue acuñando otra), DELETE /me, que revoca todas a la vez junto con "
        "la cuenta, y POST /security/leaked-key, que solo acepta el webhook "
        "firmado de GitHub. Ninguna deja al dueño apagar una clave concreta al momento, "
        "que es lo que hace falta cuando una se filtra o deja de usarse."
    ),
    "POST /api/v1/me/profile/preview": (
        "Se miró GET /analytics/scoring, que puntúa siempre con el perfil guardado: "
        "no admite uno de prueba, y unos pesos con sus palabras clave y CPV no caben "
        "en una query. PUT /me/profile lo aceptaría, pero guardándolo. La vista previa "
        "necesita además las dos pasadas (prueba y guardado) sobre el mismo universo "
        "en una sola respuesta, para poder decir cuánto se mueve cada oportunidad."
    ),
    "GET /api/v1/notifications/alerts": (
        "Se miró GET /notifications: devuelve las 30 alertas más recientes con las no "
        "leídas primero, sin total ni desplazamiento, y arrastra los contadores de "
        "mercado (`hoy`, deprecado pero aún calculado por compatibilidad), una consulta "
        "sobre licitaciones que cada página de «Ver todas» y cada refresco de la campana "
        "pagarían sin pintarla. Ampliarlo con filtro y paginación habría mezclado dos "
        "contratos en uno; la bandeja paginada con filtro de lectura y el número sin leer "
        "es la que pide la campana «solo lo tuyo»."
    ),
    "GET /api/v1/pursuits/{pursuit_id}/preguntas": (
        "Se miró GET /pursuits/{id}/kit, el kit de presentación: sus filas salen de "
        "lo que el pliego exige aportar y tienen estado de cumplimiento, no texto, fecha de "
        "envío ni respuesta. GET /pursuits/{id}/tasks son tareas internas, sin citas ni "
        "propuestas; y GET /licitaciones/{id}/ficha-pliego no contrasta el pliego con el "
        "anuncio ni sabe qué ha preguntado cada organización (CU-48)."
    ),
    "POST /api/v1/pursuits/{pursuit_id}/preguntas": (
        "Se miró POST /pursuits/{id}/tasks: una tarea tiene título, responsable y "
        "vencimiento, y obligaría a mandar desde el cliente el texto y las citas de una "
        "propuesta, que solo el servidor puede afirmar. POST del kit marca filas que ya "
        "existen; aquí nace una pregunta nueva o se adopta o descarta una propuesta (CU-48)."
    ),
    "PATCH /api/v1/pursuits/{pursuit_id}/preguntas/{clave}": (
        "Se miró PATCH /pursuits/{id}, que cambia la oportunidad y su etapa, y PATCH "
        "/pursuits/{id}/tasks/{task_id}, cuyos estados son abierta y hecha: ninguno guarda "
        "cuándo se envió la pregunta, qué contestó el órgano y en qué documento, ni deja "
        "cada corrección en el historial de la oportunidad (CU-48)."
    ),
    "GET /api/v1/pursuits/adjuntos/politica": (
        "Se miraron GET /pursuits/{id}/adjuntos, que devuelve una lista y no admite "
        "metadatos sin romper su contrato, y POST /pursuits/{id}/adjuntos, que solo "
        "dice que no hay almacén (503), que el fichero es grande (413) o que el tipo "
        "no vale (415) después de recibir hasta 25 MiB. /meta/filters es el catálogo "
        "de filtros de licitaciones, cacheado y ajeno. La consola necesita saber antes "
        "de ofrecer la subida si el entorno tiene almacén, el tope y la lista blanca, "
        "sin llevar su propia copia de las constantes del servidor."
    ),
    "GET /api/v1/watchlist/rules/vencimientos": (
        "Se miraron GET /competitive/renovaciones y su resumen, que filtran por UN segmento: "
        "dos reglas serían dos llamadas con contratos repetidos que el navegador tendría que "
        "juntar y contar (AGENTS.md §3.8, ADR-014); y GET /watchlist/rules/{rule_id}/matches, "
        "que solo trae licitaciones abiertas. Mi Watchlist enseña los contratos que se acaban "
        "en el mercado de todas las reglas activas, sin repetir y con su total."
    ),
    "PUT /api/v1/watchlist/rules/{rule_id}/equipo": (
        "PUT /watchlist/rules/{rule_id} reemplaza criterios y solo lo usa el titular. "
        "Un miembro necesita gestionar su propio consentimiento, asumir la revisión o "
        "confirmarla sin editar la alerta ni interrumpir las entregas de los demás."
    ),
    "POST /api/v1/webhooks/email/{proveedor}": (
        "Se miró POST /webhooks y sus hijas, que gestionan suscripciones de SALIDA con "
        "sesión; POST /security/leaked-key, el único webhook entrante, que revoca claves de "
        "API con su propia firma; y POST /publico/alertas/baja, que da de baja a quien abre "
        "su enlace. Ninguna recibe del proveedor de correo que una dirección rebotó o se "
        "quejó, y sin eso se le seguía escribiendo (runbook correo-transaccional §5)."
    ),
    "POST /api/v1/telemetria/eventos": (
        "Se miró POST /feedback, que guarda texto libre de una persona en BD (lo "
        "contrario de esto), GET /metrics, que solo lee, y los pageviews de Vercel, que "
        "no dicen qué acción se usa. Los 23 eventos de producto de la web iban solo a "
        "Vercel Web Analytics y en el plan Hobby se pierden (402): sin ellos la Ola 3 "
        "del plan 2026-10 no puede decidir qué espacio sobra (backlog, «La telemetría "
        "de producto»). Solo incrementa contadores de Prometheus, sin BD ni identidad."
    ),
    "POST /api/v1/auth/totp/recovery-codes": (
        "Se miró POST /auth/totp/confirm, que entrega los códigos solo al confirmar un "
        "alta sin confirmar (con el segundo factor activo responde 400), y DELETE "
        "/auth/totp, que quita el segundo factor. Hasta ahora, tener códigos nuevos "
        "exigía desactivarlo y volver a darlo de alta, dejando la cuenta sin él entre "
        "medias (backlog, flecos de funcionalidades-2026-10). Esta los regenera con un "
        "código vigente del autenticador y sin tocar el secreto."
    ),
    "GET /api/v1/licitaciones/{id_externo:path}/memoria.docx": (
        "Se miró GET /licitaciones/{id}/guion.pdf, que descarga el mismo guion: es un papel "
        "para leer, y quien redacta la memoria tiene que copiar cada criterio a mano a un "
        "documento nuevo. Esta da ese documento con los apartados puestos y el hueco para "
        "escribir. No es un formato más de guion.pdf porque el contenido cambia (guía "
        "borrable, título del contrato, párrafos en blanco) y la ruta lleva la extensión."
    ),
    "DELETE /api/v1/me/sessions": (
        "Se miró POST /auth/logout-all, que cierra también la sesión que lo pide, y DELETE "
        "/me/sessions/{session_id}, que va de una en una. Echar a los demás dispositivos "
        "sin salir del propio no se podía hacer de una vez."
    ),
    "GET /api/v1/me/account": (
        "Se miró GET /auth/me, que da nombre y correo pero no dice si la cuenta tiene "
        "contraseña ni qué proveedor está vinculado, y es la lectura más caliente de la "
        "sesión: la pide el marco en cada carga. Eso solo lo necesita Ajustes."
    ),
    "PATCH /api/v1/me/account": (
        "Se miró PATCH /me/profile, que edita el perfil comercial (CPV, regiones, "
        "importes), no el nombre de la persona. El nombre salía del alta y no había "
        "forma de corregirlo, aunque es lo que ve el equipo en comentarios y tareas."
    ),
    "GET /api/v1/me/mcp-clients": (
        "Se miró GET /me/sessions, que lee user_sessions (navegadores). Los clientes MCP "
        "conectados por OAuth viven en mcp_oauth_tokens y ninguna pantalla los "
        "enseñaba: se podía autorizar un cliente y no volver a verlo."
    ),
    "PUT /api/v1/pursuits/direccion/carga": (
        "GET de carga solo calcula escenarios. El editor de tareas pertenece a una oportunidad; "
        "la disponibilidad semanal y las ausencias se guardan por miembro y organización."
    ),
    "GET /api/v1/pursuits/{pursuit_id}/kit/control": (
        "Se miró GET /pursuits/{id}/kit, que solo lee documentos. El control contrasta "
        "también decisión, margen y revisiones privadas sin exponer costes en la ficha general."
    ),
    "PUT /api/v1/pursuits/{pursuit_id}/kit/control": (
        "Se miró POST /pursuits/{id}/kit, que marca un documento. Una revisión debe "
        "validar el conjunto por huella y registrar el esfuerzo sin alterar el estado oficial."
    ),
    "GET /api/v1/pursuits/{pursuit_id}/costes": (
        "Se miró GET /pursuits/{id}: su respuesta la leen el tablero, la presentación de "
        "comité y la ficha en PDF, y el coste de la empresa no puede salir por ahí. Y GET "
        "/licitaciones/{id}/escenarios-precio y /simulador, que son del expediente y se "
        "responden igual a cualquier organización."
    ),
    "PUT /api/v1/pursuits/{pursuit_id}/costes": (
        "Se miró PATCH /pursuits/{id}, que cambia columnas sueltas de la oportunidad y "
        "publica cada cambio en su historial y en los webhooks: las líneas de coste son "
        "otra tabla, se reemplazan enteras y su detalle no debe quedar en ninguno de los dos."
    ),
    "GET /api/v1/pursuits/{pursuit_id}/kit/documentos/{plantilla}.docx": (
        "Se miró POST /licitaciones/{id}/memoria.docx, que es del expediente y no lleva datos "
        "de la empresa, y GET /pursuits/{id}/adjuntos/{adjunto_id}, que sirve un fichero "
        "guardado: este se compone en cada descarga y no se guarda."
    ),
    "GET /api/v1/pursuits/{pursuit_id}/kit/documentos/{plantilla}": (
        "Se miró GET /pursuits/{id}/kit: decir qué falta exige componer el documento y leer "
        "las páginas del pliego, y el kit se recarga con cada marcado. Se pide al abrir un "
        "documento, y cambia con el tipo de IVA."
    ),
    "DELETE /api/v1/me/mcp-clients/{client_id}": (
        "Se miró DELETE /me/sessions/{session_id}, que solo cierra sesiones de navegador, y "
        "la revocación OAuth del servidor MCP, que exige tener el token: la persona no lo "
        "tiene. Sin esta, retirar el acceso obligaba a cerrar todas las sesiones."
    ),
    "POST /api/v1/auth/password/first": (
        "Se miró POST /auth/password, que exige la contraseña actual, y POST "
        "/auth/password-reset/request, que a propósito no sirve a cuentas sin contraseña "
        "(es público). Quien entra con Google o Microsoft solo podía crear una fingiendo "
        "darse de alta otra vez."
    ),
    "GET /api/v1/organizations/{organization_id}/api-keys": (
        "Se miró GET /me/keys, que lista las claves de la persona, y GET /admin/api-keys, "
        "que es de la instancia. Una clave de la organización la gestionan todos sus owner "
        "y admin (RFC 2026-12-26 de claves de organización)."
    ),
    "POST /api/v1/organizations/{organization_id}/api-keys": (
        "Se miró POST /me/keys: la clave que crea es de la persona y se apaga cuando cambia "
        "la contraseña o borra la cuenta, así que la integración del equipo moría con ella. No es un "
        "campo más de esa ruta porque cambian quién puede (owner/admin) y qué permisos caben."
    ),
    "DELETE /api/v1/organizations/{organization_id}/api-keys/{key_id}": (
        "Se miró DELETE /me/keys/{key_id}, que solo revoca las propias: esta la puede "
        "revocar cualquier owner o admin, la creara quien la creara."
    ),
    "POST /api/v1/organizations/{organization_id}/api-keys/{key_id}/rotate": (
        "Se miró POST /me/keys/rotate, que exige ser el dueño de la clave. Rotar la de la "
        "organización es lo que toca justo cuando quien la creó ya no está."
    ),
    # ── Equipo: personas, alcance y método (CU-06, CU-12, CU-41) ────────────
    "POST /api/v1/pursuits/historico": (
        "Se miró POST /pursuits, que abre una oferta viva: nace sin decidir, avisa al equipo y "
        "crea las tareas de la plantilla. Pasarle dos mil ofertas cerradas mandaría dos mil "
        "avisos, y no sabe enseñar antes qué fila casa con qué expediente (CU-59)."
    ),
    "POST /api/v1/pursuits/historico/lectura": (
        "Se miró POST /organizations/{id}/documentos/lectura, que lee un certificado en PDF y "
        "devuelve su tipo y su caducidad. Aquí el fichero es una hoja de cálculo y lo que "
        "vuelve son sus filas, para decir qué columna es cada dato antes de revisarlas."
    ),
    "GET /api/v1/pursuits/pulso": (
        "Se miró GET /pursuits/direccion/carga, que es de owner y admin y no dice qué "
        "tareas, y GET /pursuits/actividad, que es una lista por fecha cortada por página: no "
        "dice qué oferta lleva días quieta ni qué deja sin dueño quien se va del equipo."
    ),
    "GET /api/v1/organizations/{organization_id}/alcance": (
        "Se miró GET /pursuits/{id}/checklist, que contrasta UN pliego con la capacidad "
        "declarada. La pregunta «qué acreditación me abre más concursos» cruza todos los "
        "abiertos del ámbito y no cabe en ella."
    ),
    "POST /api/v1/organizations/{organization_id}/documentos/lectura": (
        "Se miró POST /organizations/{id}/documentos, que guarda el fichero y exige el tipo y "
        "la caducidad ya escritos. Leerlos antes de confirmar no puede dejar nada guardado."
    ),
    "POST /api/v1/organizations/go-no-go/efecto": (
        "Se miró PUT /organizations/go-no-go/weights, que guarda y es de owner y admin, y GET "
        "/pursuits/{id}/go-no-go, que puntúa una con los pesos guardados. Ensayar unos pesos "
        "sobre todas las que están por decidir no lo hacía ninguna."
    ),
    "GET /api/v1/organizations/{organization_id}/report-schedule/vista-previa": (
        "Se miró GET /organizations/{id}/report-schedule, que dice cuándo sale y a quién, y GET "
        "/pursuits/metrics, que no separa lo de la semana ni cuenta los plazos por delante. "
        "Encender un correo sin saber qué va a contar es encenderlo a ciegas."
    ),
    # ── Biblioteca de documentos de la organización (CU-45) ─────────────────
    "GET /api/v1/organizations/{organization_id}/documentos": (
        "Se miró GET /pursuits/{id}/adjuntos, que cuelga de una oportunidad y muere con "
        "ella, y GET /organizations/{id}/capabilities, que declara certificaciones sin "
        "fichero. El documento que se repite en cada oferta no tenía dónde vivir."
    ),
    "POST /api/v1/organizations/{organization_id}/documentos": (
        "Se miró POST /pursuits/{id}/adjuntos: exige una oportunidad y no lleva tipo, título "
        "ni vigencia. Comparte sus reglas de fichero y su cuota, no su dueño."
    ),
    "PATCH /api/v1/organizations/{organization_id}/documentos/{documento_id}": (
        "Se miró PUT /organizations/{id}/capabilities, que reescribe el perfil entero y no "
        "sabe de ficheros. Sin esta, renovar una fecha obligaba a borrar y volver a subir."
    ),
    "DELETE /api/v1/organizations/{organization_id}/documentos/{documento_id}": (
        "Se miró DELETE /pursuits/adjuntos/{id}, que es un borrado lógico y conserva el "
        "binario (v131). Aquí puede haber currículos: se borra de verdad."
    ),
    "GET /api/v1/organizations/{organization_id}/documentos/{documento_id}/enlace": (
        "Se miró GET /pursuits/adjuntos/{id}/enlace: autoriza por la oportunidad y firma otro "
        "dominio; con el mismo, el enlace de un adjunto abriría un documento con su id."
    ),
    "GET /api/v1/organizations/{organization_id}/documentos/{documento_id}/descargar": (
        "Se miró GET /pursuits/adjuntos/{id}/descargar: lee pursuit_attachments y su firma no "
        "vale para un documento de la biblioteca, que es justo lo que se busca."
    ),
    "POST /api/v1/pursuits/{pursuit_id}/adjuntos/desde-biblioteca": (
        "Se miró POST /pursuits/{id}/adjuntos, cuyo cuerpo es el fichero crudo: usarlo "
        "obligaría a bajar el documento al navegador y volver a subirlo."
    ),
    # ── Obligaciones del contrato ganado (CU-49) ────────────────────────────
    "GET /api/v1/pursuits/cartera/{cartera_id}/obligaciones": (
        "Se miró GET /pursuits/cartera, que trae fechas e importe de cada contrato y se pide "
        "para la tabla entera: colgar de cada fila las obligaciones leería una ficha de pliego "
        "por contrato. GET /pursuits/cartera/{id}/eventos son los hechos que publica la fuente, "
        "no lo que el equipo revisa, y la ficha del pliego no sabe qué se aceptó."
    ),
    "POST /api/v1/pursuits/cartera/{cartera_id}/obligaciones": (
        "Se miró POST /pursuits/{id}/tasks, que crea un pendiente con fecha: una obligación "
        "no se hace y se cierra, se revisa muchas veces, y su cita, su importe y sus "
        "penalizaciones no caben en una tarea."
    ),
    "PATCH /api/v1/pursuits/cartera/{cartera_id}/obligaciones/{clave}": (
        "Se miró PATCH /pursuits/cartera/{id}, que fija la fecha de fin del contrato y "
        "devuelve el contrato. Aceptar o descartar es sobre una de sus obligaciones y "
        "escribe en el ledger, no en la fila de la cartera."
    ),
    "POST /api/v1/pursuits/cartera/{cartera_id}/obligaciones/{clave}/revisiones": (
        "Se miró PATCH sobre la propia obligación, pero una revisión no la cambia: se añade "
        "a su historial y no se edita. Marcar hecha la tarea (PATCH /pursuits/{id}/tasks/{id}) "
        "no dice si se cumplió ni cuánto se penalizó."
    ),
    "POST /api/v1/pursuits/adjuntos/{attachment_id}/revision": (
        "Se miró PUT /pursuits/{id}/kit/control, que registra lo que una persona comprobó de la "
        "oferta entera y crea una versión en su historial. Revisar un documento es un trabajo de "
        "la cola sobre un solo adjunto y no cambia esa revisión. Leer el resultado no estrena "
        "ruta: sale en GET /pursuits/{id}/kit/control."
    ),
    # ── Órganos, se sigan o no (diseño 2026-12-31) ──────────────────────────
    "GET /api/v1/organos": (
        "Se miró GET /analytics/organos, que da un ranking por número de licitaciones sin "
        "páginas, sin abiertas ni vencimientos y contando la tabla entera, listas agregadas "
        "de PSCP incluidas; GET /cuentas/resumen, que tiene esas cifras solo de los órganos "
        "que ya sigues; y GET /cuentas/buscar-organos, que solo busca por nombre. Cambiar lo "
        "que cuenta el primero rompería su contrato público."
    ),
    "GET /api/v1/organos/reparto": (
        "Se miró GET /analytics/organos, cuya concentración es solo por licitaciones y cuenta "
        "otro universo, y GET /organos, que responde Pagina[T]: la convención no deja poner "
        "totales al lado de la página, y el cliente no puede sumarlos (ADR-014)."
    ),
    "GET /api/v1/organos/ficha": (
        "Se miró GET /cuentas/{id}, que solo existe para lo que ya sigues, corta los "
        "vencimientos en 20 y no trae cifras por órgano; y GET /analytics/organos/{organo}, que "
        "no sabe de abiertas, plazos, vencimientos ni de lo que tu equipo tiene con él."
    ),
    "GET /api/v1/analytics/organos/{organo:path}": (
        "No es una operación nueva: es GET /analytics/organos/{organo}, que salió de la línea "
        "base al admitir los 32 nombres de órgano con barra, que antes daban 404."
    ),
    # ── Enlaces compartibles de comité (CU-40 / CU-44) ──────────────────────
    "GET /api/v1/pursuits/compartido/{token}": (
        "Se miró GET /pursuits/{id} y GET /pursuits/{id}/ficha.pdf, pero ambos exigen sesión "
        "autenticada y pertenecen a la organización. Dirección externa o socios de UTE sin "
        "cuenta necesitan leer la vista de comité sin costes internos ni margen (CU-44)."
    ),
    "GET /api/v1/pursuits/{pursuit_id}/enlaces-compartidos": (
        "Se miró GET /pursuits/{id}, que ya devuelve el detalle completo de la oportunidad en "
        "cada recarga: listar los enlaces compartidos activos y revocados es gestión de acceso "
        "aparte, como las claves o los adjuntos."
    ),
    "POST /api/v1/pursuits/{pursuit_id}/enlaces-compartidos": (
        "Se miró GET /pursuits/{id}/ficha.pdf y GET /exports/calendario/enlace: el primero es "
        "un fichero estático sin revocación y el segundo es un calendario personal. Emitir un "
        "token revocable con caducidad requiere su propio alta."
    ),
    "DELETE /api/v1/pursuits/{pursuit_id}/enlaces-compartidos/{link_id}": (
        "Se miró DELETE /pursuits/adjuntos/{id} y DELETE /me/keys/{id}: ninguno alcanza la "
        "tabla pursuit_share_links. Un enlace compartido para un comité o socio de UTE tiene "
        "que poder revocarse al instante."
    ),
    "POST /api/v1/empresas/reviews": (
        "Se miró POST /empresas/reviews/{review_id}, que decide una sola: la cola une una "
        "página entera de golpe, y eran hasta 100 peticiones contra un límite de 120 por "
        "minuto. Las que pasaban de ahí se rechazaban, junto con el resto de la pantalla."
    ),
    "GET /api/v1/admin/users/{user_id}/aviso": (
        "Se miró GET /admin/users/{user_id}, que trae lo que la persona tiene y recibe sin mirar "
        "ningún expediente, y POST /watchlist/rules/preview, que enseña a su dueño lo que una "
        "regla suya dejó fuera. Ninguna responde por un expediente concreto y por todas las "
        "reglas que avisan a esa persona, y meterlo en la ficha evaluaría las reglas al abrirla."
    ),
    # ── Consola del administrador (CU-20) ───────────────────────────────────
    "GET /api/v1/admin/avisos": (
        "Se miró GET /health, que dice si la API y la base responden en este momento, y GET "
        "/admin/ejecuciones, que lee la cola de trabajo paso a paso. Ninguna trae lo que "
        "encontró el healthcheck (fuentes paradas, copias sin ensayar, alertas sin salir), que "
        "corre en Actions y solo hablaba por correo. /health además es pública."
    ),
    "GET /api/v1/admin/base-datos": (
        "Se miró GET /analytics/quality, que mide el contenido de las licitaciones y no cuánto "
        "ocupa, y GET /health, que es pública. Qué tablas hacen crecer la base es dato de "
        "operación y no lo sirve ninguna ruta."
    ),
    "GET /api/v1/admin/altas": (
        "Se miró GET /analytics/source-freshness, que dice si la última pasada de cada fuente "
        "terminó bien, no cuánto entró, y la lee cualquier usuario al abrir Datos: contar altas "
        "por día recorre semanas de licitaciones y solo le sirve a quien opera."
    ),
    "GET /api/v1/admin/correos": (
        "Se miró GET /admin/ejecuciones, que enseña si el paso del cierre terminó bien, no "
        "cuántos correos salieron, rebotaron o esperan, ni ve los que envía la API (contraseñas, "
        "invitaciones); y POST /webhooks/email/{proveedor}, que solo escribe los rebotes."
    ),
    # ── Tareas automáticas de la consola ────────────────────────────────────
    "GET /api/v1/admin/tareas": (
        "Se miró GET /admin/ejecuciones: lee los pasos del cierre de la tabla jobs, y los "
        "workflows programados (pliegos, revisión, sondeo, mantenimiento) no dejan fila ahí; "
        "solo lo sabe la API de GitHub, que puede tardar o no contestar. GET /health da el "
        "commit de la API, pero no el último integrado ni el del MCP con los que compararlo."
    ),
    "POST /api/v1/admin/tareas/{workflow}/lanzar": (
        "Se miró POST /admin/dlq/{id}/reintentar: reencola una extracción fallida para la "
        "próxima pasada, no lanza ninguna. Ninguna ruta arranca un workflow, y hacerlo a mano "
        "exigía entrar en GitHub con permiso de escritura sobre el repositorio."
    ),
    # ── Consola del administrador: pliegos y expediente (CU-20) ─────────────
    "GET /api/v1/admin/pliegos": (
        "Se miró GET /analytics/quality, que cuenta documentos y fichas de todo el archivo "
        "para cualquier usuario, y GET /admin/ejecuciones, que dice si el trabajo corrió pero "
        "no cuántos expedientes en plazo se quedaron sin ficha ni por qué."
    ),
    "GET /api/v1/admin/expedientes/{id_externo:path}": (
        "Se miró GET /licitaciones/{id} y las colas de /admin/revision/* y /admin/dlq: el "
        "detalle es para quien licita y no lleva errores ni colas, y cada cola se lista "
        "entera, sin poder preguntar qué hay de un expediente."
    ),
    "GET /api/v1/admin/ia": (
        "Se miró GET /admin/ejecuciones (pasos y cola, sin gasto), GET /metrics (Prometheus, "
        "sin topes ni cuentas) y GET /models/{name}/versions (los modelos propios de ML, no "
        "los de lenguaje): ninguno dice cuánto se ha gastado ni qué modelo hace cada tarea."
    ),
    "GET /api/v1/admin/organizaciones": (
        "Se miró GET /organizations, que solo lista las de quien pregunta; GET /admin/users, que "
        "da personas y su último inicio de sesión, no organizaciones; y GET /pursuits/metrics y "
        "/direccion, que miran una organización por dentro. Ninguna dice qué cliente se ha "
        "parado, en qué paso se quedó ni si el piloto cumple su criterio de salida."
    ),
    "POST /api/v1/admin/solicitudes-acceso/grants": (
        "Se miró PATCH /admin/solicitudes-acceso/{id} con `conceder`, que exige el id de una "
        "solicitud: a quien llega por conversación, o a quien invitó una organización, había "
        "que rellenarle el formulario público en su nombre."
    ),
    "POST /api/v1/admin/solicitudes-acceso/grants/{grant_id}/aviso": (
        "Se miró PATCH /admin/solicitudes-acceso/{id} con `notificar`, que no reenvía a una "
        "solicitud ya atendida a propósito (pulsar dos veces no escribe dos veces) y no llega a "
        "una concesión sin solicitud. Volver a escribir tiene que ser una acción aparte."
    ),
    "GET /api/v1/admin/solicitudes-acceso/invitados": (
        "Se miró GET /organizations/{id}/invitations, que solo ven los gestores de cada "
        "organización y no dice si el invitado puede entrar: decírselo a ellos dejaría sondear "
        "qué dominios tienen acceso. GET /admin/solicitudes-acceso lista a quien lo pidió, no a "
        "quien invitaron."
    ),
    "GET /api/v1/analytics/mercado": (
        "Se miró lo que pedía Mercado, siete rutas de /analytics (trends, trends-cpv, geography, "
        "tecnologias, tecnologias/detail, forecast/volume y resumen/timeline): cada una da su "
        "corte de toda la base, sin un año contra el anterior sobre las mismas fuentes, y "
        "ninguna da el presupuesto típico, las ofertas por contrato ni los órganos de una "
        "tecnología. Esta las sustituye con una sola petición, que además es lo que deja "
        "comparar una tecnología con otra sin mezclar universos (CU-54)."
    ),
    "GET /api/v1/radar/subcontratas": (
        "Se miró GET /renovaciones, que lista contratos adjudicados pero por cuándo vencen y con "
        "los filtros de las reglas de seguimiento; GET /analytics/scoring, que solo puntúa lo "
        "abierto; y GET /empresas/{id}/adjudicaciones, que pide saber ya de qué empresa. Ninguna "
        "cruza lo recién adjudicado con el perfil ni aparta lo que ha ganado la propia "
        "organización, y hacerlo en la pantalla sería calcular analítica en el cliente (CU-61)."
    ),
}


def leer_base(ruta: Path = _BASE) -> set[str]:
    """Operaciones de la línea base. Ignora líneas vacías y comentarios ``#``."""
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    return {s for linea in lineas if (s := linea.strip()) and not s.startswith("#")}


def operaciones() -> list[str]:
    """Operaciones que expone la app hoy, como ``"MÉTODO /ruta"``.

    Reusa el recorrido de ``scripts/gen_status.py`` para que ``docs/STATUS.md``
    y este gate no puedan contar dos superficies distintas.
    """
    for carpeta in (_ROOT, _ROOT / "scripts"):
        if str(carpeta) not in sys.path:
            sys.path.insert(0, str(carpeta))
    import gen_status

    return sorted(f"{metodo} {ruta}" for metodo, ruta in gen_status._endpoints())


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="imprime las operaciones actuales")
    parser.add_argument("--count", action="store_true", help="imprime solo el conteo")
    args = parser.parse_args(argv)

    actuales = set(operaciones())

    if args.count:
        print(len(actuales))
        return 0
    if args.list:
        print("\n".join(sorted(actuales)))
        return 0

    base = leer_base()
    sin_justificar = sorted(actuales - base - set(NUEVAS))
    fosiles_base = sorted(base - actuales)
    fosiles_nuevas = sorted(set(NUEVAS) - actuales)
    duplicadas = sorted(set(NUEVAS) & base)
    motivos_cortos = sorted(
        op for op, motivo in NUEVAS.items() if len(motivo.strip()) < MOTIVO_MINIMO
    )

    if sin_justificar:
        print(
            f"{len(sin_justificar)} operación(es) NUEVA(s) sin justificar:",
            file=sys.stderr,
        )
        for op in sin_justificar:
            print(f"  - {op}", file=sys.stderr)
        print(
            "\nAGENTS.md §0: antes de añadir una superficie, comprobá que ninguna "
            "existente cubre ya el caso (un filtro más, un campo más en un DTO, "
            "otra vista del mismo recurso). Si de verdad hace falta, añadí la "
            "operación a NUEVAS en scripts/check_api_surface.py con el motivo: qué "
            "superficie miraste y por qué no alcanza. La línea base "
            "(api/superficie_congelada.txt) no admite líneas nuevas.",
            file=sys.stderr,
        )
    for ops, que in (
        (
            fosiles_base,
            "línea(s) de api/superficie_congelada.txt ya no "
            "existen en la app: bórralas, la base solo puede encoger.",
        ),
        (fosiles_nuevas, "entrada(s) de NUEVAS ya no existen en la app: bórralas."),
        (
            duplicadas,
            "entrada(s) de NUEVAS ya están en la línea base: "
            "una operación heredada no necesita motivo, quitalas de NUEVAS.",
        ),
        (
            motivos_cortos,
            "motivo(s) de NUEVAS no dicen qué superficie "
            f"existente se miró (menos de {MOTIVO_MINIMO} caracteres):",
        ),
    ):
        if ops:
            print(f"\n{len(ops)} {que}", *(f"  - {op}" for op in ops), sep="\n", file=sys.stderr)

    if sin_justificar or fosiles_base or fosiles_nuevas or duplicadas or motivos_cortos:
        return 1

    heredadas = len(actuales & base)
    print(
        f"Ratchet de superficie OK: {len(actuales)} operaciones "
        f"({heredadas} de la línea base, {len(NUEVAS)} añadidas con motivo)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
