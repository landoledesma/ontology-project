FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYDANTIC_AI_NO_BANNER=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml ./
COPY packages ./packages
COPY services/worker ./services/worker
COPY services/pipeline/ecommerce_ontology_pipeline/__init__.py ./services/pipeline/ecommerce_ontology_pipeline/__init__.py
COPY services/api/ecommerce_ontology_api/__init__.py ./services/api/ecommerce_ontology_api/__init__.py

RUN uv pip install --system --no-cache -e .

ENTRYPOINT ["python", "-m", "ecommerce_ontology_worker.cli"]
CMD ["serve-worker"]
