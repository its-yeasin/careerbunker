"""Built-in skills dictionary and deterministic keyword extraction.

Shared by the resume parser (skill categorisation), resume tailoring, ATS
checks, cover letters and — optionally — the matching engine.

``extract_keywords(text)`` returns canonical skill names found in ``text`` in
order of first appearance.  Matching is boundary-aware and handles names with
punctuation (``C++``, ``C#``, ``.NET``, ``Node.js``, ``CI/CD``).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Dict, Iterable, List, Optional, Pattern, Tuple

# canonical name → (category, [aliases])  ·  categories mirror skills.category:
# language|framework|database|cloud|tool|technical|soft|domain
_RAW: List[Tuple[str, str, Tuple[str, ...]]] = [
    # ── Languages ──────────────────────────────────────────────────────────
    ("Python", "language", ("python", "python3")),
    ("JavaScript", "language", ("javascript", "js", "es6", "ecmascript")),
    ("TypeScript", "language", ("typescript",)),
    ("Java", "language", ("java",)),
    ("Kotlin", "language", ("kotlin",)),
    ("Swift", "language", ("swift",)),
    ("Objective-C", "language", ("objective-c", "objective c")),
    ("C++", "language", ("c++", "cpp")),
    ("C#", "language", ("c#", "csharp", "c sharp")),
    ("Go", "language", ("golang",)),
    ("Rust", "language", ("rust",)),
    ("Ruby", "language", ("ruby",)),
    ("PHP", "language", ("php",)),
    ("Scala", "language", ("scala",)),
    ("Elixir", "language", ("elixir",)),
    ("Erlang", "language", ("erlang",)),
    ("Haskell", "language", ("haskell",)),
    ("Clojure", "language", ("clojure",)),
    ("Dart", "language", ("dart",)),
    ("Lua", "language", ("lua",)),
    ("Perl", "language", ("perl",)),
    ("MATLAB", "language", ("matlab",)),
    ("Julia", "language", ("julia",)),
    ("Solidity", "language", ("solidity",)),
    ("SQL", "language", ("sql",)),
    ("Bash", "language", ("bash", "shell scripting", "shell script")),
    ("PowerShell", "language", ("powershell",)),
    ("HTML", "language", ("html", "html5")),
    ("CSS", "language", ("css", "css3")),
    ("Sass", "language", ("sass", "scss")),
    ("GraphQL", "language", ("graphql",)),
    ("Assembly", "language", ("assembly",)),
    ("VBA", "language", ("vba",)),
    ("COBOL", "language", ("cobol",)),
    # ── Frameworks & libraries ─────────────────────────────────────────────
    ("React", "framework", ("react", "react.js", "reactjs")),
    ("React Native", "framework", ("react native",)),
    ("Next.js", "framework", ("next.js", "nextjs")),
    ("Vue.js", "framework", ("vue", "vue.js", "vuejs")),
    ("Nuxt", "framework", ("nuxt", "nuxt.js")),
    ("Angular", "framework", ("angular", "angularjs")),
    ("Svelte", "framework", ("svelte", "sveltekit")),
    ("Redux", "framework", ("redux",)),
    ("jQuery", "framework", ("jquery",)),
    ("Tailwind CSS", "framework", ("tailwind", "tailwindcss", "tailwind css")),
    ("Bootstrap", "framework", ("bootstrap",)),
    ("Node.js", "framework", ("node.js", "nodejs", "node")),
    ("Express", "framework", ("express", "express.js", "expressjs")),
    ("NestJS", "framework", ("nestjs", "nest.js")),
    ("Deno", "framework", ("deno",)),
    ("Django", "framework", ("django",)),
    ("Flask", "framework", ("flask",)),
    ("FastAPI", "framework", ("fastapi",)),
    ("Ruby on Rails", "framework", ("rails", "ruby on rails", "ror")),
    ("Laravel", "framework", ("laravel",)),
    ("Symfony", "framework", ("symfony",)),
    ("Spring", "framework", ("spring", "spring boot", "springboot")),
    (".NET", "framework", (".net", "dotnet", "asp.net", ".net core")),
    ("Flutter", "framework", ("flutter",)),
    ("SwiftUI", "framework", ("swiftui",)),
    ("Electron", "framework", ("electron",)),
    ("Phoenix", "framework", ("phoenix",)),
    ("Gin", "framework", ("gin",)),
    ("Pandas", "framework", ("pandas",)),
    ("NumPy", "framework", ("numpy",)),
    ("SciPy", "framework", ("scipy",)),
    ("scikit-learn", "framework", ("scikit-learn", "sklearn", "scikit learn")),
    ("TensorFlow", "framework", ("tensorflow",)),
    ("PyTorch", "framework", ("pytorch", "torch")),
    ("Keras", "framework", ("keras",)),
    ("Hugging Face", "framework", ("hugging face", "huggingface", "transformers")),
    ("LangChain", "framework", ("langchain",)),
    ("Spark", "framework", ("spark", "apache spark", "pyspark")),
    ("Hadoop", "framework", ("hadoop",)),
    ("Airflow", "framework", ("airflow", "apache airflow")),
    ("dbt", "framework", ("dbt",)),
    ("Celery", "framework", ("celery",)),
    ("gRPC", "framework", ("grpc",)),
    ("Jest", "framework", ("jest",)),
    ("Cypress", "framework", ("cypress",)),
    ("Playwright", "framework", ("playwright",)),
    ("Selenium", "framework", ("selenium",)),
    ("pytest", "framework", ("pytest",)),
    ("JUnit", "framework", ("junit",)),
    ("Storybook", "framework", ("storybook",)),
    ("Three.js", "framework", ("three.js", "threejs")),
    ("D3.js", "framework", ("d3", "d3.js")),
    ("Unity", "framework", ("unity", "unity3d")),
    ("Unreal Engine", "framework", ("unreal", "unreal engine")),
    # ── Databases & data stores ────────────────────────────────────────────
    ("PostgreSQL", "database", ("postgresql", "postgres", "psql")),
    ("MySQL", "database", ("mysql",)),
    ("MariaDB", "database", ("mariadb",)),
    ("SQLite", "database", ("sqlite",)),
    ("SQL Server", "database", ("sql server", "mssql", "ms sql")),
    ("Oracle", "database", ("oracle", "oracle db")),
    ("MongoDB", "database", ("mongodb", "mongo")),
    ("Redis", "database", ("redis",)),
    ("Elasticsearch", "database", ("elasticsearch", "elastic search", "opensearch")),
    ("Cassandra", "database", ("cassandra",)),
    ("DynamoDB", "database", ("dynamodb",)),
    ("Firebase", "database", ("firebase", "firestore")),
    ("Supabase", "database", ("supabase",)),
    ("Snowflake", "database", ("snowflake",)),
    ("BigQuery", "database", ("bigquery", "big query")),
    ("Redshift", "database", ("redshift",)),
    ("Neo4j", "database", ("neo4j",)),
    ("ClickHouse", "database", ("clickhouse",)),
    ("Kafka", "database", ("kafka", "apache kafka")),
    ("RabbitMQ", "database", ("rabbitmq",)),
    ("Pinecone", "database", ("pinecone",)),
    # ── Cloud & DevOps ─────────────────────────────────────────────────────
    ("AWS", "cloud", ("aws", "amazon web services")),
    ("Azure", "cloud", ("azure", "microsoft azure")),
    ("Google Cloud", "cloud", ("gcp", "google cloud", "google cloud platform")),
    ("Docker", "cloud", ("docker", "containers", "containerization")),
    ("Kubernetes", "cloud", ("kubernetes", "k8s", "eks", "gke", "aks")),
    ("Terraform", "cloud", ("terraform",)),
    ("Ansible", "cloud", ("ansible",)),
    ("Helm", "cloud", ("helm",)),
    ("Serverless", "cloud", ("serverless", "aws lambda", "lambda")),
    ("EC2", "cloud", ("ec2",)),
    ("S3", "cloud", ("s3",)),
    ("CloudFormation", "cloud", ("cloudformation",)),
    ("Vercel", "cloud", ("vercel",)),
    ("Netlify", "cloud", ("netlify",)),
    ("Heroku", "cloud", ("heroku",)),
    ("Cloudflare", "cloud", ("cloudflare",)),
    ("Linux", "cloud", ("linux", "unix", "ubuntu")),
    ("Nginx", "cloud", ("nginx",)),
    ("CI/CD", "cloud", ("ci/cd", "ci cd", "continuous integration", "continuous delivery", "continuous deployment")),
    ("GitHub Actions", "cloud", ("github actions",)),
    ("GitLab CI", "cloud", ("gitlab ci", "gitlab-ci")),
    ("Jenkins", "cloud", ("jenkins",)),
    ("CircleCI", "cloud", ("circleci",)),
    ("Prometheus", "cloud", ("prometheus",)),
    ("Grafana", "cloud", ("grafana",)),
    ("Datadog", "cloud", ("datadog",)),
    ("Sentry", "cloud", ("sentry",)),
    ("DevOps", "cloud", ("devops",)),
    ("SRE", "cloud", ("sre", "site reliability")),
    ("Microservices", "technical", ("microservices", "microservice", "micro-services")),
    # ── Tools ──────────────────────────────────────────────────────────────
    ("Git", "tool", ("git",)),
    ("GitHub", "tool", ("github",)),
    ("GitLab", "tool", ("gitlab",)),
    ("Bitbucket", "tool", ("bitbucket",)),
    ("Jira", "tool", ("jira",)),
    ("Confluence", "tool", ("confluence",)),
    ("Figma", "tool", ("figma",)),
    ("Sketch", "tool", ("sketch",)),
    ("Adobe XD", "tool", ("adobe xd",)),
    ("Photoshop", "tool", ("photoshop",)),
    ("Illustrator", "tool", ("illustrator",)),
    ("Tableau", "tool", ("tableau",)),
    ("Power BI", "tool", ("power bi", "powerbi")),
    ("Looker", "tool", ("looker",)),
    ("Excel", "tool", ("excel", "microsoft excel")),
    ("Salesforce", "tool", ("salesforce",)),
    ("HubSpot", "tool", ("hubspot",)),
    ("Postman", "tool", ("postman",)),
    ("Webpack", "tool", ("webpack",)),
    ("Vite", "tool", ("vite",)),
    ("Babel", "tool", ("babel",)),
    ("npm", "tool", ("npm", "yarn", "pnpm")),
    ("VS Code", "tool", ("vs code", "vscode")),
    ("Notion", "tool", ("notion",)),
    ("Slack", "tool", ("slack",)),
    ("Stripe", "tool", ("stripe",)),
    ("Shopify", "tool", ("shopify",)),
    ("WordPress", "tool", ("wordpress",)),
    ("SAP", "tool", ("sap",)),
    ("OpenAI API", "tool", ("openai", "openai api", "gpt-4", "chatgpt")),
    # ── Technical concepts ─────────────────────────────────────────────────
    ("REST APIs", "technical", ("rest", "restful", "rest api", "rest apis", "restful apis")),
    ("API Design", "technical", ("api design",)),
    ("System Design", "technical", ("system design", "distributed systems")),
    ("Machine Learning", "technical", ("machine learning", "ml")),
    ("Deep Learning", "technical", ("deep learning",)),
    ("NLP", "technical", ("nlp", "natural language processing")),
    ("Computer Vision", "technical", ("computer vision",)),
    ("LLMs", "technical", ("llm", "llms", "large language models", "generative ai", "genai")),
    ("Data Science", "technical", ("data science",)),
    ("Data Engineering", "technical", ("data engineering", "etl", "data pipelines", "data pipeline")),
    ("Data Analysis", "technical", ("data analysis", "data analytics", "analytics")),
    ("Statistics", "technical", ("statistics", "statistical analysis")),
    ("Testing", "technical", ("unit testing", "test automation", "automated testing", "tdd", "integration testing")),
    ("QA", "technical", ("qa", "quality assurance")),
    ("Security", "technical", ("security", "cybersecurity", "application security", "infosec")),
    ("OAuth", "technical", ("oauth", "oauth2", "openid connect", "sso")),
    ("Performance Optimization", "technical", ("performance optimization", "performance tuning")),
    ("Accessibility", "technical", ("accessibility", "a11y", "wcag")),
    ("Responsive Design", "technical", ("responsive design",)),
    ("UI/UX", "technical", ("ui/ux", "ux design", "ui design", "user experience", "user interface")),
    ("Mobile Development", "technical", ("mobile development", "ios", "android")),
    ("Frontend", "technical", ("frontend", "front-end", "front end")),
    ("Backend", "technical", ("backend", "back-end", "back end")),
    ("Full Stack", "technical", ("full stack", "full-stack", "fullstack")),
    ("Blockchain", "technical", ("blockchain", "web3", "ethereum")),
    ("Embedded Systems", "technical", ("embedded systems", "embedded", "firmware")),
    ("Networking", "technical", ("networking", "tcp/ip")),
    ("SEO", "technical", ("seo", "search engine optimization")),
    ("Observability", "technical", ("observability", "monitoring")),
    ("Event-Driven Architecture", "technical", ("event-driven", "event driven")),
    ("WebSockets", "technical", ("websockets", "websocket")),
    ("Caching", "technical", ("caching",)),
    # ── Methodologies & domain ─────────────────────────────────────────────
    ("Agile", "domain", ("agile",)),
    ("Scrum", "domain", ("scrum",)),
    ("Kanban", "domain", ("kanban",)),
    ("Product Management", "domain", ("product management",)),
    ("Project Management", "domain", ("project management",)),
    ("SaaS", "domain", ("saas", "b2b saas")),
    ("E-commerce", "domain", ("e-commerce", "ecommerce")),
    ("Fintech", "domain", ("fintech", "payments")),
    ("Healthcare", "domain", ("healthcare", "healthtech", "hipaa")),
    ("GDPR", "domain", ("gdpr",)),
    ("SOC 2", "domain", ("soc 2", "soc2")),
    ("Digital Marketing", "domain", ("digital marketing",)),
    ("Growth", "domain", ("growth marketing", "growth hacking")),
    ("Customer Success", "domain", ("customer success",)),
    # ── Soft skills ────────────────────────────────────────────────────────
    ("Leadership", "soft", ("leadership", "team leadership", "led a team", "team lead")),
    ("Mentoring", "soft", ("mentoring", "mentorship", "mentored", "coaching")),
    ("Communication", "soft", ("communication", "communication skills")),
    ("Collaboration", "soft", ("collaboration", "cross-functional", "cross functional", "teamwork")),
    ("Problem Solving", "soft", ("problem solving", "problem-solving")),
    ("Stakeholder Management", "soft", ("stakeholder management", "stakeholders")),
    ("Ownership", "soft", ("ownership",)),
    ("Remote Work", "soft", ("remote-first", "remote work", "distributed team")),
]

# Aliases needing case-sensitive, list-context matching (would otherwise match English words).
_SPECIAL: Dict[str, List[str]] = {
    "Go": [r"(?<![\w.])Go(?![\w+#-])(?!\s+(?:to|back|live|ahead|beyond|above)\b)"],
    "R": [r"(?:(?<=[,(|/•:])|(?<=[,(|/•:]\s))R(?![\w&+#.-])"],
    "C": [r"(?:(?<=[,(|/•:])|(?<=[,(|/•:]\s))C(?![\w&+#.-])"],
}
_SPECIAL_CATEGORY = {"Go": "language", "R": "language", "C": "language"}

# Aliases that are too ambiguous in prose; only matched when the text looks like a list.
_AMBIGUOUS = {"node", "rest", "spring", "express", "unity", "transformers", "torch", "lambda", "oracle", "sketch",
              "notion", "slack", "phoenix", "gin", "security", "embedded", "analytics", "monitoring", "caching",
              "containers", "payments", "stakeholders", "ownership", "communication", "ios", "android", "ml",
              "js", "sap", "s3", "helm", "excel", "rails", "julia", "swift", "rust", "dart", "go", "electron",
              "growth", "qa", "seo", "agile", "leadership", "collaboration"}
_LIST_ONLY = {"node", "spring", "express", "unity", "transformers", "torch", "lambda", "oracle", "sketch", "notion",
              "slack", "phoenix", "gin", "electron", "julia", "sap", "helm"}

CATEGORY_LABELS = {
    "language": "Languages",
    "framework": "Frameworks & Libraries",
    "database": "Databases & Messaging",
    "cloud": "Cloud & DevOps",
    "tool": "Tools",
    "technical": "Technical",
    "domain": "Domain & Methods",
    "soft": "Professional",
}

SKILL_CATEGORIES: Dict[str, str] = {name: cat for name, cat, _ in _RAW}
SKILL_CATEGORIES.update(_SPECIAL_CATEGORY)


def _alias_pattern(alias: str) -> str:
    esc = re.escape(alias).replace(r"\ ", r"[\s\-]+")
    return rf"(?<![\w.+#/]){esc}(?![\w+#]|\.\w)"


@lru_cache(maxsize=1)
def _compiled() -> Tuple[List[Tuple[str, Pattern[str], bool]], Dict[str, str]]:
    patterns: List[Tuple[str, Pattern[str], bool]] = []
    alias_map: Dict[str, str] = {}
    for name, _cat, aliases in _RAW:
        alias_set = {name.lower(), *[a.lower() for a in aliases]}
        for a in alias_set:
            alias_map[a] = name
        plain = sorted((a for a in alias_set if a not in _LIST_ONLY), key=len, reverse=True)
        if plain:
            patterns.append((name, re.compile("|".join(_alias_pattern(a) for a in plain), re.I), False))
        listy = [a for a in alias_set if a in _LIST_ONLY]
        if listy:
            patterns.append((name, re.compile("|".join(_alias_pattern(a) for a in listy), re.I), True))
    for name, pats in _SPECIAL.items():
        patterns.append((name, re.compile("|".join(pats)), False))
        alias_map[name.lower()] = name
    alias_map["golang"] = "Go"
    return patterns, alias_map


def _looks_like_list(text: str, start: int, end: int) -> bool:
    """True when the match sits in a comma/pipe/bullet separated list or a 'Skills:'-style line."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start : line_end if line_end != -1 else len(text)]
    if re.search(r"[,|•·;/]", line) and len(line) < 400:
        return True
    return ":" in line[: max(0, start - line_start)]


def extract_keywords(text: str, limit: Optional[int] = None) -> List[str]:
    """Canonical skill names mentioned in ``text`` (dictionary based), ordered by first appearance."""
    if not text:
        return []
    found: List[Tuple[int, str]] = []
    seen = set()
    patterns, _ = _compiled()
    for name, pat, list_only in patterns:
        if name in seen:
            continue
        for m in pat.finditer(text):
            if list_only and not _looks_like_list(text, m.start(), m.end()):
                continue
            found.append((m.start(), name))
            seen.add(name)
            break
    found.sort()
    names = [n for _, n in found]
    # "React Native" implies the React token matched inside it; keep both (both are true mentions).
    return names[:limit] if limit else names


def keyword_counts(text: str) -> Dict[str, int]:
    """How often each canonical keyword appears (used to weight job requirements)."""
    out: Dict[str, int] = {}
    if not text:
        return out
    patterns, _ = _compiled()
    for name, pat, list_only in patterns:
        n = 0
        for m in pat.finditer(text):
            if list_only and not _looks_like_list(text, m.start(), m.end()):
                continue
            n += 1
        if n:
            out[name] = out.get(name, 0) + n
    return out


def canonical_skill(name: str) -> str:
    """Map a free-form skill string to its canonical dictionary name (or return it tidied)."""
    raw = (name or "").strip()
    if not raw:
        return ""
    _, alias_map = _compiled()
    return alias_map.get(raw.lower(), raw)


def guess_category(name: str, default: str = "technical") -> str:
    canon = canonical_skill(name)
    if canon in SKILL_CATEGORIES:
        return SKILL_CATEGORIES[canon]
    low = (name or "").lower()
    if any(w in low for w in ("communication", "leadership", "teamwork", "mentor", "collaborat", "negotiat", "presentation", "time management", "problem")):
        return "soft"
    if any(w in low for w in ("english", "spanish", "french", "german", "mandarin", "arabic", "hindi", "bengali", "portuguese", "japanese")):
        return "language"
    hits = extract_keywords(name)
    if hits:
        return SKILL_CATEGORIES.get(hits[0], default)
    return default


def same_skill(a: str, b: str) -> bool:
    return canonical_skill(a).lower() == canonical_skill(b).lower()


def normalize_skill_set(names: Iterable[str]) -> Dict[str, str]:
    """lower(canonical) → original display name."""
    out: Dict[str, str] = {}
    for n in names:
        if not n:
            continue
        key = canonical_skill(n).lower()
        out.setdefault(key, n)
    return out
