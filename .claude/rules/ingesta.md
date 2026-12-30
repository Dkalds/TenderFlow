---
paths:
  - "scraper/**"
  - "scheduler/**"
---

# Ingesta y jobs

- Toda escritura pasa por `db.upsert` o es igual de idempotente: el job se
  re-ejecuta sin duplicar. Lo que falla va a la DLQ
  ([runbook](../../docs/runbooks/dlq-replay.md)).
- `scraper/` no contiene clasificadores: `scraper/ml_classifier.py`,
  `scraper/tech_classifier.py` y `scraper/ml_pipeline.py` son alias para los
  `.pkl` ya publicados. El código está en `services/ml/`.
- Usá los wrappers de reintento y circuit breaker que ya hay en `scraper/`.
- Un job nuevo declara su plano ([ADR-012](../../docs/adr/ADR-012-plano-unico-orquestacion.md));
  `make job-parity` lo comprueba. Si toca `.github/workflows/`, cumplí las
  condiciones de AGENTS.md §6.
- Un anuncio puede llegar por varias fuentes y se cuenta una vez
  ([ADR-026](../../docs/adr/ADR-026-caminos-de-lectura-y-precedencia-tecnologica.md)).
- Lanzar un scrape, un workflow o un script contra producción es una acción
  externa: solo si el usuario pidió esa acción concreta, o si cumple la condición
  que AGENTS.md §6 le pone (`migrate.yml`).
