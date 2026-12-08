FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml ./
COPY packages ./packages
COPY services/pipeline ./services/pipeline
COPY services/worker/ecommerce_ontology_worker/__init__.py ./services/worker/ecommerce_ontology_worker/__init__.py
COPY services/api/ecommerce_ontology_api/__init__.py ./services/api/ecommerce_ontology_api/__init__.py

RUN uv pip install --system --no-cache -e .

ENTRYPOINT ["python", "-m", "ecommerce_ontology_pipeline.cli"]
CMD ["run-all"]
