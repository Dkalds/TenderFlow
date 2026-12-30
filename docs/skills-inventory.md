<!-- generado por scripts/gen_skills_inventory.py — no editar a mano -->

# Inventario de skills

Derivado de [`skills-lock.json`](../skills-lock.json) y el frontmatter de cada
`SKILL.md` en [`.claude/skills/`](../.claude/skills/). Regenerar con
`python scripts/gen_skills_inventory.py` tras instalar/actualizar un skill.
Ver AGENTS.md §7 para qué significa `trust`.

Total: 26 skills.

| Skill | Trust | Source | Descripción |
| --- | --- | --- | --- |
| `accessibility` | community | addyosmani/web-quality-skills | Audit and improve web accessibility following WCAG 2.2 guidelines. Use when asked to "improve accessibility", "a11y audit", "WCAG… |
| `animation-vocabulary` | community | emilkowalski/skill | Reverse-lookup glossary that turns a vague description of a web animation or motion effect into its exact term ("the bouncy thing when… |
| `apple-design` | community | emilkowalski/skill | Apple's approach to interface design and fluid, physical motion, translated for the web. Use when building or reviewing gesture-driven… |
| `bash-defensive-patterns` | community | wshobson/agents | Master defensive Bash programming techniques for production-grade scripts. Use when writing robust shell scripts, CI/CD pipelines, or… |
| `emil-design-eng` | community | emilkowalski/skill | Emil Kowalski's design-engineering rules for UI polish and motion - whether to animate, easing, durations, springs, press feedback,… |
| `error-discovery` | community | ai-evals-course/evals-skills | Run error analysis on a dataset. Build a review UI, select diverse samples, monitor annotations, and organize failure modes. |
| `eval-audit` | community | ai-evals-course/evals-skills | Audit an LLM eval pipeline and surface problems: missing error analysis, unvalidated judges, vanity metrics, etc. Use when inheriting… |
| `find-animation-opportunities` | community | emilkowalski/skill | Search a codebase or UI for places that don't animate but should, and reject everything that shouldn't. Read-only; it proposes motion… |
| `impeccable` | community | pbakaus/impeccable | Use to design, redesign, critique, audit, polish or animate a frontend: websites, landing pages, dashboards, app UI, components, native… |
| `improve-animations` | community | emilkowalski/skill | Survey a codebase's animation and motion code as a senior motion advisor, then produce a prioritized audit and self-contained… |
| `pandas-pro` | community | jeffallan/claude-skills | Performs pandas DataFrame operations for data analysis, manipulation, and transformation. Use when working with pandas DataFrames, data… |
| `pick-ui-library` | community | emilkowalski/skill | Pick the right library for a given frontend task from a curated, opinionated list — numbers, OTP inputs, charts, command menus,… |
| `ponytail` | community | DietrichGebert/ponytail | Lazy senior dev mode: the smallest change that fully solves the task, and a reply a busy human understands in one read. Use on any… |
| `python-patterns` | community | affaan-m/everything-claude-code | Pythonic idioms, PEP 8 standards, type hints, and best practices for building robust, efficient, and maintainable Python applications. |
| `review-animations` | community | emilkowalski/skill | Reviews animation and motion code against a high craft bar derived from Emil Kowalski's design engineering philosophy. Default to… |
| `scikit-learn` | community | davila7/claude-code-templates | Machine learning in Python with scikit-learn. Use when working with supervised learning (classification, regression), unsupervised… |
| `security-audit` | community | cloudflare/security-audit-skill | Security guidance and vulnerability review for codebases, APIs, services, CLI tools, libraries, and daemons. Use for security… |
| `seo` | community | addyosmani/web-quality-skills | Optimize for search engine visibility and ranking. Use when asked to "improve SEO", "optimize for search", "fix meta tags", "add… |
| `sqlalchemy-alembic-expert-best-practices-code-review` | community | wispbit-ai/skills | SQLAlchemy ORM and Alembic migration best practices for building safe, performant database schemas. This skill should be used when… |
| `agent-browser` | first-party | vercel-labs/agent-browser | Browser automation CLI for AI agents. Use when a task needs a real, interactive browser - navigating, filling forms, clicking,… |
| `frontend-design` | first-party | anthropics/skills | Create distinctive, production-grade frontend interfaces with high design quality. Use this skill when the user asks to build web… |
| `supabase` | first-party | supabase/agent-skills | Use when doing ANY task involving Supabase. Triggers: Supabase products (Database, Auth, Edge Functions, Realtime, Storage, Vectors,… |
| `supabase-postgres-best-practices` | first-party | supabase/agent-skills | Postgres performance optimization and best practices from Supabase. Use this skill when writing, reviewing, or optimizing Postgres… |
| `vercel-composition-patterns` | first-party | vercel-labs/agent-skills | React composition patterns that scale. Use when refactoring components with |
| `vercel-react-best-practices` | first-party | vercel-labs/agent-skills | React and Next.js performance optimization guidelines from Vercel Engineering. This skill should be used when writing, reviewing, or… |
| `web-design-guidelines` | first-party | vercel-labs/agent-skills | Review UI code for Web Interface Guidelines compliance. Use when asked to "review my UI", "check accessibility", "audit design",… |
