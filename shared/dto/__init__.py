"""Tipos Pydantic v2 compartidos por MÁS DE UNA ruta de la API.

Eso es lo que este módulo es. **No** es «el contrato público del sistema»: el
contrato lo define el esquema OpenAPI que genera FastAPI a partir de todos los
modelos de respuesta, y la mayoría de ellos vive junto a su ruta en
``api/routes/*`` (unos 116 de los ~304 ``BaseModel`` del repo) o junto a su
función de dominio en ``services/analytics/*``. Decir aquí que este fichero era
el contrato invitaba a dos errores opuestos: creer que basta con leerlo para
conocer la API, y creer que cualquier DTO nuevo tiene que aterrizar aquí.

**El criterio para que un modelo viva en este módulo es la compartición**: lo
usan dos o más rutas (``PaginatedResponse``, ``StatusOk``, ``CreatedId``…), o
es una primitiva del contrato que no pertenece a ningún recurso concreto
(``SafeStr``, ``PgDateTime``, ``MAX_PAGE_LIMIT``). Un modelo de una sola ruta
se queda en su ruta: traerlo aquí no lo hace más público, solo lo aleja de lo
que describe.

**Y no puede haber dos modelos con el mismo nombre en el esquema.** Si los hay,
FastAPI los desambigua con un prefijo de módulo y eso reescribe en bloque
``components["schemas"]`` de ``web/src/generated/api.d.ts``, rompiendo el
frontend que lo referencia. Este módulo llegó a tener tres colisiones vivas
—``LicitacionSummary``, ``LicitacionDetail`` y ``AdjudicacionSummary``
existían aquí *y* en ``api/routes/licitaciones.py``, con tipos distintos— que
no explotaron por un pelo: las de aquí no las alcanzaba ninguna ruta, así que
nunca llegaron al esquema. Se borraron el 2026-09-03, junto con
``ClusterSummary`` y ``KpiSnapshotDTO``, que tampoco tenían llamadores.

**Un submódulo por dominio** (2026-10-25). Hasta entonces esto era un único
``shared/dto.py`` de 2.482 líneas, y cada agente que añadía un DTO tocaba el
mismo fichero: con varios en paralelo era el conflicto de merge más probable
del repo. Las «anclas por stream» del plan de arquitectura 2026-09 v2 eran el
parche para eso; el paquete las sustituye:

- ``primitivas``: ``PgDateTime`` y ``SafeStr``.
- ``publico``: la proyección pública indexable (``LicitacionPublica``).
- ``paginacion``: ``Pagina`` (``PaginatedResponse``), ``CursorPaginatedResponse`` y topes.
- ``errores``: ``Error`` (``ProblemDetail``), la forma única del error (RFC 9457).
- ``genericos``: ``StatusOk``, ``CreatedId``, ``TotalCount``…
- ``watchlist``: favoritos, reglas y seguimientos.
- ``analitica``: cobertura de métricas y dosier competitivo.
- ``organizaciones``: miembros, configuración, invitaciones y auditoría.
- ``capacidad``: NIF, documentación y solvencia de la organización.
- ``biblioteca``: documentos que la organización reutiliza entre ofertas.
- ``cuentas``: cuentas objetivo, etiquetas y calendario.
- ``organos``: todos los órganos de contratación y su reparto.
- ``pursuits``: oportunidades, comentarios, métricas y calidad del Radar.
- ``revision_documento``: lo que encuentra el revisor en un documento de la oferta.
- ``agenda``: la agenda de Mi Pipeline.
- ``investigador``: la ficha de filtros de una pregunta y su respuesta.
- ``jobs``: estado de la cola de trabajo.
- ``condiciones``: condiciones oficiales de PLACSP.
- ``filtros``: los filtros del listado de licitaciones (``FiltrosLicitacion``).
- ``marcos``: acuerdos marco y SDA en la ficha.
- ``modificaciones``: modificaciones de contrato publicadas, en la ficha.
- ``obligaciones``: obligaciones de un contrato ganado y sus revisiones.
- ``relicitacion``: cuándo se espera el concurso siguiente de un contrato.
- ``historico``: importar las ofertas de años anteriores desde una hoja.
- ``subcontratas``: contratos grandes de otra empresa, para ofrecerse en ellos.
- ``sin_adjudicar``: lo que se cerró sin adjudicar y la convocatoria que lo repite.

Este ``__init__`` re-exporta todo lo público, así que **se importa siempre del
paquete** (``from shared.dto import X``) y nunca del submódulo: dónde vive un
modelo es un detalle que puede volver a moverse. Un DTO nuevo va al submódulo de
su dominio y se re-exporta solo; aquí solo se añade un submódulo nuevo. El nombre
del componente OpenAPI sale de la clase, no del módulo, así que mover un modelo de
submódulo no cambia el contrato.

Uso::

    from shared.dto import PaginatedResponse, SafeStr, StatusOk
"""

from shared.dto.agenda import *  # noqa: F403
from shared.dto.analitica import *  # noqa: F403
from shared.dto.biblioteca import *  # noqa: F403
from shared.dto.capacidad import *  # noqa: F403
from shared.dto.condiciones import *  # noqa: F403
from shared.dto.cuentas import *  # noqa: F403
from shared.dto.errores import *  # noqa: F403
from shared.dto.filtros import *  # noqa: F403
from shared.dto.genericos import *  # noqa: F403
from shared.dto.historico import *  # noqa: F403
from shared.dto.investigador import *  # noqa: F403
from shared.dto.jobs import *  # noqa: F403
from shared.dto.marcos import *  # noqa: F403
from shared.dto.modificaciones import *  # noqa: F403
from shared.dto.obligaciones import *  # noqa: F403
from shared.dto.organizaciones import *  # noqa: F403
from shared.dto.organos import *  # noqa: F403
from shared.dto.paginacion import *  # noqa: F403
from shared.dto.primitivas import *  # noqa: F403
from shared.dto.publico import *  # noqa: F403
from shared.dto.pursuits import *  # noqa: F403
from shared.dto.relicitacion import *  # noqa: F403
from shared.dto.revision_documento import *  # noqa: F403
from shared.dto.sin_adjudicar import *  # noqa: F403
from shared.dto.subcontratas import *  # noqa: F403
from shared.dto.watchlist import *  # noqa: F403
