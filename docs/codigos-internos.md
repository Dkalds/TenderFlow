# Códigos que aparecen en el código

Comentarios, docstrings y tests citan códigos cortos (`S2.1`, `D16`, `F2.8`) de
planes ya ejecutados. Aquí está qué significa cada uno. Lo que el código hace hoy
lo dice el código, no esta tabla.

**La lista está cerrada.** Un comentario nuevo explica el porqué con palabras o
enlaza un ADR; no estrena códigos. `scripts/check_docs_codigo.py` falla si el
código cita uno con punto (`S2.1`) o una decisión de dos cifras (`D16`) que no
esté aquí. El texto completo de los planes está en el historial de git:
`git log --diff-filter=D -- docs/plans docs/archive/plans`.

## De qué plan es un código

| Forma | Origen |
|---|---|
| `D10`…`D45` | Decisiones del propietario; tabla de abajo |
| `D50`…`D58` | [Plan de foco de piloto](plans/2026-10-plan-foco-piloto.md); `B1`…`B6` con «plan 2026-10» son sus ítems. Los que cita el código están también abajo |
| `O0.x`, `S1`…`S8`, `T1`…`T7` | Plan de arquitectura v2 |
| `C1`…`C9` | Su plan complementario |
| `F1.x`…`F6.x` (con punto) | Plan de funcionalidades |
| `F6`…`F13`, `A1`…`A6` (sin punto) | Plan «Pliegos+RAG»: `F6` metadatos de adjuntos, `F7` descarga y extracción, `F8` chunks y embeddings, `F9` búsqueda híbrida, `F10` evaluación del RAG, `F11` calibración, `F12` reglas de vigilancia, `F13` sesión o clave en `/me` y webhooks |
| `D1`…`D8` y `F07`, `F19`, `F46`… en `web/` | [Auditoría de UX](UX_AUDIT.md) |
| `D1`…`D5`, `F0`…`F5` en la clasificación «¿es TI?» | [Clasificación en tres niveles](plans/2026-09-27-clasificacion-tres-niveles.md) |
| `D1`…`D5` en la evaluación de la ficha | [Evaluación de la ficha](plans/2026-10-eval-ficha-pliego.md) |

`O0.x` y `S1`…`S7` tienen dos orígenes. El primer plan de septiembre usó los mismos números
y algunos tests `test_s*` son suyos: si la columna de v2 no cuadra con lo que
estás leyendo, es la otra.

## Decisiones

| Código | Decisión |
|---|---|
| `D10` | Preautorización de migraciones y workflows de aquel plan; sin efecto hoy: manda `AGENTS.md` §6 |
| `D11` | El perfil de capacidad de una organización vive en tablas propias, no en `settings_json` |
| `D12` | Una oportunidad puede ser de un lote: `pursuits.lote_id` nulo significa expediente completo |
| `D13` | Teams y Slack van por plantillas del webhook genérico, sin OAuth por plataforma |
| `D14` | Lo que pide un usuario lo corre un worker; lo programado, el plano de orquestación. [ADR-028](adr/ADR-028-cola-de-trabajo-y-worker.md) |
| `D15` | `/search/semantic` sirve la fusión RRF y dice en `source` qué camino se ejecutó |
| `D16` | Lo que no viene de una fuente cubierta se declara fuera de alcance en `/cobertura`; un conector nuevo, solo a petición escrita |
| `D17` | Microsoft Entra ID multi-tenant con lista de dominios. [ADR-037](adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md) |
| `D18` | `user_key` se congela con un ratchet y se migra a `user_id` por olas. [ADR-030](adr/ADR-030-identidad-user-id-y-oidc.md) |
| `D19` | Retirar un endpoint: primero `deprecated=True` y después un RFC con fecha |
| `D20` | Preautorización de migraciones y workflows de aquel plan; sin efecto hoy: manda `AGENTS.md` §6 |
| `D21` | Tres columnas de importe con su base declarada. [ADR-032](adr/ADR-032-semantica-del-importe-y-maestro-de-organos.md) |
| `D22` | Maestro de órganos con clave DIR3 y nombre normalizado de respaldo. [ADR-032](adr/ADR-032-semantica-del-importe-y-maestro-de-organos.md) |
| `D23` | Una republicación pendiente de revisar no sale en Radar ni en la web pública; en Detalle, con aviso |
| `D24` | El conector de PSCP descarta lo que no tiene señal tecnológica y cuenta lo descartado |
| `D25` | Claves de API de organización además de personales, con tier en el límite de peticiones |
| `D26` | Los errores del navegador van a tabla propia y se ven en `/ops`, sin SDK externo |
| `D27` | Preview por PR solo para la API, sin staging permanente |
| `D28` | El diccionario de tecnologías es una tabla versionada por hash y editable desde `/ops` |
| `D29` | `/ask` exige citas estructuradas y dice cuándo no hay fuente en el pliego |
| `D30` | Go/no-go: cinco criterios fijos con pesos por organización |
| `D31` | Preautorización de migraciones y workflows de aquel plan; sin efecto hoy: manda `AGENTS.md` §6 |
| `D32` | Los hitos del procedimiento no se construyen: CODICE no publica los eventos de apertura (0 % de 735 entradas medidas) |
| `D33` | El guion de la oferta técnica es un esquema de puntos con citas, nunca prosa |
| `D34` | Probabilidad por etapa con valores por defecto, editable por owner y admin |
| `D35` | CRM por plantilla de webhook y CSV; conector nativo, solo a petición escrita |
| `D36` | Sin boletín público hasta tener dominio propio y política para suscriptores |
| `D37` | Los motivos de pérdida son una lista cerrada |
| `D38` | Etiquetas libres por organización, hasta treinta, sobre favoritos, oportunidades y cuentas |
| `D39` | Preautorización de migraciones y workflows de aquel plan; sin efecto hoy: manda `AGENTS.md` §6 |
| `D40` | Radar tecnológico para integradores TI: la taxonomía se ensancha dentro de TI |
| `D41` | Modelo de venta y alta autoservicio: sin tomar, es del propietario |
| `D42` | Antes de un conector autonómico se mide cuánto llega ya por agregación a PLACSP |
| `D43` | El worker puede ejecutar el registro de jobs (`SCHEDULER_PLANE=worker`). [ADR-033](adr/ADR-033-plano-de-cron-en-el-worker.md) |
| `D44` | Interfaz en castellano; catalán, euskera y gallego, en el dato |
| `D45` | El aislamiento por organización lo da la aplicación, con RLS de respaldo. [ADR-034](adr/ADR-034-rls-por-tenant.md) |
| `D52` | La ficha nocturna prioriza lo abierto que casa con alguna regla de vigilancia, con tope de gasto |
| `D53` | Al completar el perfil de una organización se crea una regla de vigilancia por tecnología |
| `D54` | La oportunidad abría en el checklist asistido de go/no-go, con la matriz plegada; desde el 2026-12-31 abre en el Resumen, y el checklist es la vista Encaje |
| `D55` | La probabilidad del clasificador no se enseña como señal mientras no haya una versión activa que pasó su gate |

## Plan de arquitectura v2

| Código | v2 | Primer plan de septiembre |
|---|---|---|
| `O0.1` | Producción al día de schema | Lanzar `migrate.yml` |
| `O0.2` | Un solo camino de despliegue | Severidad por paso en el cierre |
| `O0.3` | Alertas que llegan (D5) | Retrain de predictivos |
| `O0.4` | Mínimo privilegio en BD (S6.4 del plan anterior) | Verde en `security.yml` |
| `O0.5` | Decisiones y backlog reconciliados | Merge de señal de pliego tolerante |
| `O0.6` | La superficie no promete lo que el backend no hace | `ml_scoring` deja de depender del disco del runner |
| `O0.7` | Documentación que el código no desmiente | Borrado GDPR de cuenta |
| `O0.8` | — | Calendario ICS con ámbito de organización |
| `S1.1` | Invitaciones pendientes | Predicados con dueño |
| `S1.2` | OIDC genérico y Microsoft Entra ID (D17) | Test de literales |
| `S1.3` | Dominio propio | Cuatro grafías de «abierta» |
| `S1.4` | Ratchet de `user_key` (D18, fase 1) | `ml_*` pertenece al plano ML |
| `S2.1` | Identidad fiscal de la organización (D11) | Retirar el pipeline legacy de los caminos vivos |
| `S2.2` | Perfil de capacidad | Linaje que no se borra |
| `S2.3` | Contraste ficha × capacidad | Frescura por fuente |
| `S2.4` | Afinidad desde la capacidad | Docstring del chunking |
| `S2.5` | — | Saltos en verde |
| `S3.1` | Pursuit por lote (D12) | Estado honesto de `ml_tecnologias` |
| `S3.2` | Calidad del Radar | Un solo resolvedor de artefactos |
| `S3.3` | Pesos propuestos, nunca aplicados solos | Origen del margen en el Radar |
| `S3.5` | — | Cobertura de features nula |
| `S4.1` | Outbox sobre `domain_events` | Un constructor de filtros |
| `S4.2` | Webhooks por organización | `/analytics/competitors` acotado |
| `S4.3` | Plantillas Teams y Slack (D13) | Tenencia obligatoria |
| `S4.4` | Reglas más ricas | `api/app.py` como composition root |
| `S4.5` | Alertas de cambio en expedientes seguidos | Whitelist TID251 −4 |
| `S4.6` | Asignaciones y comentarios por email | CSRF único |
| `S4.7` | — | El DTO dice la verdad |
| `S4.8` | — | Cachés |
| `S5.1` | Tabla `jobs` | Prefetch en servidor con hidratación |
| `S5.2` | Los trabajos a demanda salen de la API | Cinco páginas monolito |
| `S5.3` | Worker en Render | Rutas muertas |
| `S5.4` | Cierre post-ingesta por pasos independientes | Cliente único |
| `S5.6` | — | Peso muerto |
| `S5.8` | — | Tests donde toca |
| `S5.9` | — | Toaster y providers en un sitio |
| `S6.1` | Población de entrenamiento acotada | Render verificado |
| `S6.2` | Etiquetas no circulares para tecnología | Schema aplicado = cabeza del repo |
| `S6.3` | Golden set por active learning | Alertas que llegan |
| `S6.4` | Criterio de promoción escrito para baja v2 y retención v1 | Mínimo privilegio en BD |
| `S6.5` | Predicción por lote | CI más barato |
| `S7.1` | S5.1, S5.2 y S5.9 del plan anterior | Caminos de lectura analítica y precedencia de tecnología |
| `S7.2` | Formularios con esquema | Runbooks |
| `S7.3` | Feature flags: leer o borrar | — |
| `S7.4` | Inspectores desde `md` | Cabeceras de verdad |
| `S8.1` | Almacén de objetos para binarios | — |
| `S8.2` | DOCX, ODT y ZIP | — |
| `S8.3` | OCR para escaneados | — |
| `S8.4` | Artefactos de modelo en el mismo bucket | — |
| `T1` | Seguimiento unificado (`follows`) | — |
| `T2` | Núcleo tipado: columnas sombra de `licitaciones` | — |
| `T3` | Tecnología: una sola verdad | — |
| `T4` | `user_key` → `user_id`, fase 2 | — |
| `T5` | Pre-radar y calendario de compra | — |
| `T6` | Informes programados | — |
| `T7` | Cobertura declarada | — |

## Plan complementario

| Código | Qué es |
|---|---|
| `C1.1` | Importe con semántica (D21) |
| `C1.2` | Maestro de órganos (D22) |
| `C1.3` | Predecesor y similares |
| `C1.4` | Lotes de primera clase en el contrato |
| `C2.1` | Sesiones visibles y revocables una a una |
| `C2.2` | Ciclo de vida de la organización |
| `C2.3` | API keys con autoservicio y tiers (D25) |
| `C2.4` | Webhooks con reintento y re-entrega |
| `C2.5` | Vulnerabilidades con plazo |
| `C2.6` | Errores de cliente con vista (D26) |
| `C2.7` | Preferencias de notificación |
| `C2.8` | CSP sin `unsafe-inline` en estilos |
| `C2.9` | Presupuesto de `/ask` por organización |
| `C3.1` | Imagen de la API sin ML |
| `C3.2` | Agregados sin pandas de tabla completa |
| `C3.3` | Alertas de latencia (SLO 3 y 6) |
| `C3.4` | Suite más rápida |
| `C3.5` | Preview por PR para la API (D27) |
| `C3.6` | Hoja de costes |
| `C3.7` | Peso de `graphify-out/` |
| `C4.1` | PSCP acotado (D24) |
| `C4.2` | Republicaciones (D23) |
| `C4.3` | Euskadi y Galicia por API oficial |
| `C4.4` | Fechas imposibles |
| `C4.5` | Umbrales calibrados de `audit_domain_truth` |
| `C4.6` | Cuatro tablas de salud a dos |
| `C4.7` | Completitud de adjudicaciones por fuente |
| `C5.1` | Golden set de extracción de fichas |
| `C5.2` | Un solo selector de páginas |
| `C5.3` | Citas estructuradas en `/ask` (D29) |
| `C5.4` | Feedback del asistente persistido |
| `C5.5` | Caché de respuestas del LLM |
| `C5.6` | Diccionario de tecnologías como dato (D28) |
| `C5.7` | Versión de embeddings y re-embedding |
| `C5.8` | Clusters y proyectos: decisión por uso |
| `C6.1` | Tareas de la oportunidad |
| `C6.2` | Menciones en comentarios |
| `C6.3` | Adjuntos propios |
| `C6.4` | Plantilla de go/no-go ponderada (D30) |
| `C6.5` | Mi baja frente al mercado |
| `C6.6` | Notas en seguimientos |
| `C6.7` | Exportar el pipeline |
| `C7.1` | Remediación axe |
| `C7.2` | S5.8 del plan de septiembre |
| `C7.3` | Primer uso |
| `C7.4` | `title=` a `Tooltip` por olas |
| `C7.5` | Ajustes en un sitio |
| `C7.6` | Presupuesto de bundle |
| `C7.7` | Captura clara en la portada |
| `C7.8` | Ortografía castellana |
| `C8.1` | Política de deprecación |
| `C8.2` | Detector de cambios breaking |
| `C8.3` | Contrato consumidor-proveedor |
| `C8.4` | Idempotencia en el resto de escrituras de usuario |
| `C8.5` | S4.10 del plan de septiembre |
| `C9.1` | ADR que v2 exige |
| `C9.2` | Documentos que el código desmiente, segunda tanda |
| `C9.3` | Política de retención publicada |
| `C9.4` | Registro de tratamientos y encargo para organizaciones |
| `C9.5` | Higiene del backlog automatizada |
| `C9.6` | Estado de los RFC como dato |

`C3.0`, `C3.1` y `C3.2` son también del plan «Pliegos+RAG» cuando se citan junto a
`F13`, webhooks o `/me`: fijar la IP al enviar un webhook, sesión o clave de API en
las rutas de cuenta, e identidad de la exportación y el borrado RGPD.

## Plan de funcionalidades

| Código | Qué es |
|---|---|
| `F1.1` | Filtros que faltan en el listado y la barra de ámbito |
| `F1.2` | Búsqueda global unificada en ⌘K |
| `F1.3` | Explicación del score en lenguaje claro |
| `F1.4` | Riesgo de desierto o anulación como señal |
| `F1.5` | Cuentas objetivo: seguir un órgano |
| `F1.6` | Etiquetas de organización (D38) |
| `F1.7` | Procedimiento y tramitación legibles |
| `F1.8` | Glosario contextual |
| `F2.1` | Hitos del procedimiento (D32) |
| `F2.2` | Simulador de puntuación de la oferta |
| `F2.3` | Kit de presentación: documentos exigidos |
| `F2.4` | Tarifas por perfil y desglose del presupuesto |
| `F2.5` | Visor de página con la cita resaltada |
| `F2.6` | Guion de la oferta técnica por criterio (D33) |
| `F2.7` | Ficha de oportunidad en PDF |
| `F2.8` | Comparar expedientes |
| `F3.1` | Motivos de pérdida codificados y analítica win/loss (D37) |
| `F3.2` | Batallas directas por competidor |
| `F3.3` | Socios de UTE sugeridos |
| `F3.4` | Alertas de competidor en mi segmento |
| `F3.5` | Perfil de competidor por procedimiento y tamaño |
| `F4.1` | Valor ponderado del pipeline y previsión (D34) |
| `F4.2` | Cuadro de mando de dirección |
| `F4.3` | Cartera de contratos en ejecución |
| `F4.4` | Fecha prevista de adjudicación |
| `F4.5` | Actividad de la organización |
| `F4.6` | Plantillas de tareas por etapa |
| `F5.1` | Aviso de documentos nuevos en expedientes seguidos |
| `F5.2` | Recursos y resoluciones sobre expedientes seguidos (retirado el 2026-12-31) |
| `F5.3` | Avisos con nombre: anulación, desierto, ampliación de plazo, corrección de importe |
| `F5.4` | «Qué cambió desde tu última visita» |
| `F5.5` | Reglas con vista previa de ruido |
| `F5.6` | Silenciar y posponer |
| `F6.1` | Ámbito de mercado de la organización |
| `F6.2` | Reportar un dato incorrecto |
| `F6.3` | Exportación a CRM (D35) |
| `F6.4` | Plantillas de organización para nuevos miembros |
| `F6.5` | Hub público por órgano |
| `F6.6` | Boletín público (D36) |
