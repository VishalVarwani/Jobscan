"""A compact skills taxonomy and a fast, deterministic extractor.

The taxonomy is the cheap first pass that runs on every posting and résumé. When an
OpenAI key is configured the LLM enrichment pass adds what a dictionary cannot know;
results are merged and canonicalised through the same table.

Aliases match case-insensitively on token boundaries. An alias starting with `re:` is a
raw regex, used where case is the only thing separating a tool from an English word
("Excel" vs "excel in", "Swift" vs "swift", "Go" vs "go").
"""

from __future__ import annotations

import re
from functools import lru_cache

# canonical name -> aliases (matched case-insensitively on word boundaries)
TAXONOMY: dict[str, list[str]] = {
    # languages
    "Python": ["python"],
    "SQL": ["sql"],
    "Java": ["java"],
    "JavaScript": ["javascript", "js", "ecmascript"],
    "TypeScript": ["typescript"],
    "Go": ["golang", "go lang", r"re:(?-i:Go)(?=,| and | or |/|\))"],
    "Rust": [r"re:(?-i:Rust)"],
    "C++": ["c++", "cpp"],
    "C#": ["c#", "csharp", ".net", "dotnet"],
    "Scala": ["scala"],
    "Kotlin": ["kotlin"],
    "Swift": [r"re:(?-i:Swift)", "swiftui"],
    "PHP": ["php"],
    "Ruby": ["ruby", "ruby on rails", "rails"],
    "R": ["r programming", "rstudio"],
    "Bash": ["bash", "shell scripting"],
    # data engineering
    "Apache Spark": ["spark", "pyspark", "apache spark"],
    "Apache Kafka": ["kafka"],
    "Apache Airflow": ["airflow"],
    "dbt": ["dbt"],
    "Databricks": ["databricks", "delta lake"],
    "Snowflake": ["snowflake"],
    "BigQuery": ["bigquery", "big query"],
    "Redshift": ["redshift"],
    "ETL": ["etl", "elt", "data pipelines", "data pipeline"],
    "Data Modeling": ["data modeling", "data modelling", "dimensional modeling", "star schema"],
    "Data Warehousing": ["data warehouse", "data warehousing", "lakehouse", "data lake"],
    "Apache Flink": ["flink"],
    "Hadoop": ["hadoop", "hive"],
    "Dagster": ["dagster"],
    "Fivetran": ["fivetran", "airbyte"],
    # databases
    "PostgreSQL": ["postgresql", "postgres"],
    "MySQL": ["mysql", "mariadb"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    "Elasticsearch": ["elasticsearch", "opensearch"],
    "DynamoDB": ["dynamodb"],
    "Cassandra": ["cassandra"],
    "ClickHouse": ["clickhouse"],
    # ML / AI
    "Machine Learning": ["machine learning", "ml models", "maschinelles lernen"],
    "Deep Learning": ["deep learning", "neural networks"],
    "LLMs": ["llm", "llms", "large language model", "large language models", "generative ai", "genai"],
    "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
    "NLP": ["nlp", "natural language processing"],
    "Computer Vision": ["computer vision"],
    "PyTorch": ["pytorch"],
    "TensorFlow": ["tensorflow", "keras"],
    "scikit-learn": ["scikit-learn", "sklearn"],
    "Pandas": ["pandas", "numpy"],
    "LangChain": ["langchain", "langgraph", "llamaindex"],
    "OpenAI API": ["openai"],
    "Vector Databases": ["vector database", "vector databases", "pgvector", "pinecone", "weaviate", "qdrant"],
    "MLOps": ["mlops", "mlflow", "kubeflow", "model deployment"],
    "Prompt Engineering": ["prompt engineering"],
    "AI Agents": ["ai agents", "agentic", "multi-agent"],
    "Statistics": ["statistics", "statistical modeling", "a/b testing", "a/b tests", "causal inference"],
    # cloud / devops
    "AWS": ["aws", "amazon web services"],
    "Azure": ["azure"],
    "GCP": ["gcp", "google cloud"],
    "Docker": ["docker", "containerization"],
    "Kubernetes": ["kubernetes", "k8s", "helm"],
    "Terraform": ["terraform", "infrastructure as code", "pulumi"],
    "CI/CD": ["ci/cd", "cicd", "github actions", "gitlab ci", "jenkins"],
    "Linux": ["linux", "unix"],
    "Git": ["git", "github", "gitlab"],
    "Observability": ["observability", "prometheus", "grafana", "datadog", "opentelemetry"],
    "Ansible": ["ansible"],
    # web
    "React": ["react", "reactjs", "react.js", "next.js", "nextjs"],
    "Vue": ["vue", "vuejs", "vue.js", "nuxt"],
    "Angular": ["angular"],
    "Node.js": ["node.js", "nodejs", "node js", "express.js"],
    "HTML/CSS": ["html", "css", "sass", "tailwind"],
    "GraphQL": ["graphql"],
    "REST APIs": ["rest api", "rest apis", "restful", "api design"],
    "FastAPI": ["fastapi"],
    "Django": ["django", "flask"],
    "Spring": ["spring boot", "spring framework"],
    "Microservices": ["microservices", "distributed systems", "event-driven"],
    "gRPC": ["grpc"],
    # mobile
    "iOS": ["ios"],
    "Android": ["android"],
    "React Native": ["react native", "flutter"],
    # analytics / BI
    "Tableau": ["tableau"],
    "Power BI": ["power bi", "powerbi"],
    "Looker": ["looker"],
    "Excel": [r"re:(?-i:Excel)", "ms excel"],
    "Data Analysis": ["data analysis", "data analytics", "datenanalyse"],
    "Data Visualization": ["data visualization", "data visualisation", "dashboarding"],
    # security / qa
    "Security": ["cybersecurity", "information security", "appsec", "penetration testing"],
    "Testing": ["unit testing", "test automation", "pytest", "selenium", "cypress", "playwright"],
    # product / design / business
    "Product Management": ["product management", "product owner", "produktmanagement"],
    "Agile": ["agile", "scrum", "kanban"],
    "Project Management": ["project management", "projektmanagement", "stakeholder management"],
    "UX Design": ["ux design", "user research", "figma", "ui/ux", "ux/ui"],
    "SEO": ["seo"],
    "Content Marketing": ["content marketing", "copywriting", "social media"],
    "Sales": ["b2b sales", "account executive", "sales pipeline", "vertrieb"],
    "CRM": ["salesforce", "hubspot", "crm"],
    "Customer Success": ["customer success", "customer support", "kundenservice"],
    "Finance": ["financial modeling", "financial modelling", "accounting", "fp&a", "buchhaltung"],
    "SAP": ["sap"],
    "Recruiting": ["talent acquisition", "technical recruiting", "sourcing candidates"],
    # languages (human)
    "German": ["german", "deutsch", "deutschkenntnisse"],
    "English": ["english", "englisch", "englischkenntnisse"],
    "French": ["french", "französisch"],
    "Spanish": ["spanish", "spanisch"],
}

@lru_cache
def _compiled() -> list[tuple[str, re.Pattern[str]]]:
    out = []
    for canonical, aliases in TAXONOMY.items():
        parts = sorted({a[3:] if a.startswith("re:") else re.escape(a) for a in aliases}, key=len, reverse=True)
        # (?<![\w+#.]) / (?![\w+#]) instead of \b so "c++", "c#", ".net" and "node.js" work
        pattern = re.compile(r"(?<![\w+#./-])(?:" + "|".join(parts) + r")(?![\w+#-])", re.IGNORECASE)
        out.append((canonical, pattern))
    return out


@lru_cache
def _alias_index() -> dict[str, str]:
    index = {}
    for canonical, aliases in TAXONOMY.items():
        index[canonical.lower()] = canonical
        for alias in aliases:
            if not alias.startswith("re:"):
                index[alias.lower()] = canonical
    return index


def canonicalize(skill: str) -> str:
    """Map a free-text skill to its canonical name; unknown skills are kept, tidied."""
    key = skill.strip().lower()
    return _alias_index().get(key) or skill.strip()


def extract_skills(text: str, *, limit: int = 30) -> list[str]:
    """Return canonical skills mentioned in `text`, most-mentioned first."""
    if not text:
        return []
    scored: list[tuple[int, int, str]] = []
    for canonical, pattern in _compiled():
        matches = pattern.findall(text)
        if matches:
            first = pattern.search(text).start()  # type: ignore[union-attr]
            scored.append((-len(matches), first, canonical))
    scored.sort()
    return [name for _, _, name in scored[:limit]]


def merge_skills(*groups: list[str], limit: int = 30) -> list[str]:
    seen: dict[str, str] = {}
    for group in groups:
        for raw in group or []:
            if not raw or len(raw) > 40:
                continue
            canonical = canonicalize(raw)
            seen.setdefault(canonical.lower(), canonical)
    return list(seen.values())[:limit]
