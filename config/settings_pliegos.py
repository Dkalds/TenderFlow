"""Settings de pliegos: embeddings, RAG híbrido, ficha tipada y lotes del job nocturno.

Módulo hermano de ``config/settings.py`` (P3 «Los dos módulos-dios»): ``Settings``
hereda de esta clase, así que los nombres de las variables de entorno y el
acceso (``settings.PLIEGO_FACTS_MODEL``) son los de siempre.

Sin ``model_config`` propio, por lo mismo que ``config/settings_resumen.py``.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings


class PliegosSettings(BaseSettings):
    """Embeddings de los pliegos, /ask híbrido y fases de ``documentos_embeddings``."""

    # ── Embeddings / NLP ─────────────────────────────────────────────────
    # Modelo sentence-transformers a usar. Cambiar a un modelo multilingual para
    # soporte completo de idiomas adicionales (PT, FR, DE, IT, etc.)
    # Opciones recomendadas:
    #   "paraphrase-multilingual-MiniLM-L12-v2"   (~400 MB, rápido)
    #   "paraphrase-multilingual-mpnet-base-v2"    (~1.1 GB, mejor calidad)
    EMBEDDING_MODEL: str = "paraphrase-multilingual-MiniLM-L12-v2"
    # Versión lógica de los embeddings persistidos (documento_vectores) — si
    # cambia, se re-embebe. (El índice FAISS al que aludía originalmente se
    # retiró en 2026-07.)
    EMBEDDING_VERSION: str = "v1"

    # Extracción tipada de ficha del pliego. Requiere credencial para el modelo
    # seleccionado; se activa de forma explícita para no generar gasto por el
    # mero despliegue de la migración.
    PLIEGO_FACTS_ENABLED: bool = False
    # Extraer la ficha del pliego en background al abrir una oportunidad, si no
    # existe todavía. Es la «demanda real» que el lote nocturno no puede
    # adivinar: quien convierte un expediente en pursuit va a abrir la pestaña
    # Pliego hoy. Gasto acotado a un LLM por pursuit nuevo, y sólo si no había
    # ficha; se apaga sin tocar el job nocturno.
    PLIEGO_FACTS_ON_PURSUIT: bool = True
    # Mantener sincronizado con llm.client.DEFAULT_MODEL (lo comprueba
    # tests/test_llm_client.py). Los dos primeros valores acabaron en 410 al
    # retirarlos NVIDIA: deepseek-v4-pro el 2026-08-07 y deepseek-v4-flash-0731
    # el 2026-09-21; el tercero, nemotron-3-super, en 404 el 2026-10-20 sin
    # salir del catálogo (issue #523). La variable de repo del mismo nombre, si
    # existe, pisa este default en pliegos.yml: al cambiarlo, revisar también
    # `gh variable list`. Solo cuenta mientras no haya ningún modelo apto para
    # fichas en `llm_modelos` (ADR-044).
    PLIEGO_FACTS_MODEL: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    # Tamaños de lote por fase del job scheduler/jobs/documentos_embeddings.py.
    # pliegos.yml propaga REDIS_URL desde el secret del mismo nombre; si el
    # secret no está definido, el gate de presupuesto LLM arranca de 0 en cada
    # corrida y el tope real del batch de facts es este tamaño de lote, no un
    # presupuesto acumulado (documentado, no un bug).
    #
    # El de descarga es holgado a propósito: quien corta la fase es su tope de
    # reloj. Con 300, el 2026-12-25 los anuncios de TED que su cortafuegos
    # rechaza ocupaban hasta 175 huecos cada noche, se extraían unos 100
    # documentos y entraban unos 300: la cola (162.000) no podía bajar.
    PLIEGO_FETCH_BATCH: int = 10_000
    # Descargas a la vez **por plataforma** (PLACSP, la catalana, TED…): cada una
    # tiene su propia cola y su circuito. Bajo a propósito: el cortafuegos de
    # PLACSP rechazó casi todo del 3 al 15 de noviembre de 2026.
    PLIEGO_FETCH_HILOS: int = 3
    # Documentos por noche que pasan a ser buscables por palabras: los que se
    # descargan más los acumulados. También lo corta su tope de reloj.
    PLIEGO_CHUNK_BATCH: int = 5000
    # Holgado: con 100, el tope de reloj no llegaba a cortar y sobraba media fase.
    PLIEGO_EMBED_BATCH: int = 5000
    PLIEGO_FACTS_BATCH: int = 25
    # Fichas de más por noche, solo de licitaciones abiertas (o con oportunidad o
    # favorito) y solo mientras el gasto cuente en Redis y no llegue a medio
    # `LLM_BUDGET_USD_MONTHLY`. El 2026-12-31 entraban unas 31 abiertas de informática
    # al día y había 185 con texto sin leer. 0 = solo el lote de arriba.
    PLIEGO_FACTS_EXTRA: int = 75
    # Fichas que se leen a la vez con esa misma condición; sin ella, de una en una.
    # Casi todo el tiempo es esperar al modelo. NVIDIA atendió 8 a la vez sin rechazar
    # ninguna (2026-12-31), que es el pico de 4 fichas: cada una hace dos pasadas a la
    # vez al final. Y 4 caben en `DB_POOL_SIZE` (5).
    PLIEGO_FACTS_HILOS: int = 4
    # Tope de reloj por fase del mismo job, en segundos (0 = sin tope). El lote
    # por número no acota la duración: 300 documentos tardaron de 17 a 37 min
    # en septiembre de 2026 y 100 embeddings de 15 a más de 25, así que del run
    # #65 (2026-09-15) al #73 (2026-09-23) pliegos.yml se canceló nueve noches
    # seguidas por su `timeout-minutes` sin llegar a las fichas, a tech_signal
    # ni a la alerta de `run_cli`. Lo que no cabe en el tope se queda para el
    # lote siguiente (`aplazados` en el resumen) y las fases de después corren
    # siempre.
    PLIEGO_FETCH_MAX_SECONDS: int = 1200
    # Trocear (solo texto) y embeber se repartieron el 2026-12-25 los 15 min
    # que antes eran del embed: la suma de topes de pliegos.yml no cambia. El
    # 2026-12-30 se cambiaron los topes: trocear ya no tiene atraso (11
    # documentos) y en 5 min cabían más de 100.000 fragmentos; a los pliegos en
    # juego les faltaban unos 180.000 vectores.
    PLIEGO_CHUNK_MAX_SECONDS: int = 300
    # 600 → 1200 el 2026-12-31: quedaban unos 204.000 fragmentos en juego sin vector y
    # entran de 10.000 a 20.000 al día. Con el modelo a 40 por segundo, lo más lento
    # medido, son 48.000 por noche: de cinco a siete noches; con 600 s, más de diez. Al
    # ponerse al día la fase acaba antes sola.
    PLIEGO_EMBED_MAX_SECONDS: int = 1200
    # 30 min desde tender-facts-v6 (2026-09-28): con contexto de ~16k tokens y
    # salida de hasta 8k, cada ficha tarda de 40 a 110 s, y los 10 min de antes
    # solo daban para 6-10 fichas por noche frente a un lote de 25.
    PLIEGO_FACTS_MAX_SECONDS: int = 1800
    # Días entre reintentos de una ficha `failed` por un fallo del proveedor
    # (401, modelo retirado, respuesta vacía, tope de reloj) con la versión
    # vigente del extractor. Los demás fallos no esperan a esto: los de una
    # versión anterior se reintentan una vez y los de los documentos cuando
    # estos cambian (`TenderFactSheetsRepository.list_pending_licitaciones`).
    # Los reintentos salen del mismo lote: no suben el gasto.
    # Tres días y no una semana: el plazo de una abierta no espera, y tras tres
    # vacías seguidas el lote ya cambia de modelo (`llm/disponibilidad.py`).
    PLIEGO_FACTS_REINTENTO_DIAS: int = 3
    # Fichas «a revisar» o fallidas que se vuelven a leer por noche, aparte de las
    # nuevas y por fecha de cierre (ADR-046). El 2026-12-30 había en plazo 166 «a
    # revisar» y 48 fallidas: unas dos semanas. Solo corre si el examen de modelos
    # ha dado un segundo lector y no se ha gastado medio `LLM_BUDGET_USD_MONTHLY`.
    # 0 segundos es sin tope; 0 fichas no existe: para apagarla,
    # `PLIEGO_FACTS_ENABLED`.
    PLIEGO_RELECTURA_BATCH: int = 20
    # Con el segundo lector cada ficha son hasta tres llamadas (~1,5-2,5 min).
    PLIEGO_RELECTURA_MAX_SECONDS: int = 1800
    # Actas de la mesa que lee el modelo por noche, de todo el mercado: quién se presentó,
    # con qué puntos y a qué precio. Una llamada por acta. Las de más (`EXTRA`), con la
    # misma condición que las fichas: que el gasto cuente en Redis y quede medio mes.
    PLIEGO_ACTAS_BATCH: int = 25
    PLIEGO_ACTAS_EXTRA: int = 75
    PLIEGO_ACTAS_MAX_SECONDS: int = 1200
    # La ficha elige páginas por cercanía de sus chunks (pgvector) a consultas
    # fijas por familia, en vez de por los términos de `_TOPIC_TERMS`. Apagado
    # hasta medirlo contra el golden de fichas: cambia qué ve el LLM.
    PLIEGO_FACTS_PAGINAS_PGVECTOR: bool = False
    # Tamaño del lote de licitaciones puntuadas por corrida de la fase de
    # señal de tecnología (keywords sobre el texto del pliego).
    PLIEGO_TECH_SIGNAL_BATCH: int = 500
    # Su tope de reloj, con la regla de los de arriba. Del 2026-10-29 al
    # 2026-11-09 la fase tardó menos de 7 min las noches con menos de 200
    # licitaciones pendientes y de 15 a 17 min las cuatro que llenaron (o casi)
    # el lote; el 2026-10-30 llevaba casi 20 min cuando el job se canceló por
    # su `timeout-minutes`. A ~2 s por licitación, en 600 s caben unas 300.
    PLIEGO_TECH_SIGNAL_MAX_SECONDS: int = 600
    # Score mínimo (matched_terms ponderado por tipo de documento) para que
    # una señal de pliego entre al merge hacia ml_tecnologias/licitacion_tecnologia_score.
    PLIEGO_TECH_MIN_SCORE: float = 0.5
