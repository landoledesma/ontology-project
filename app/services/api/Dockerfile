FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYDANTIC_AI_NO_BANNER=1 \
    UV_SYSTEM_PYTHON=1

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml ./
COPY packages ./packages
COPY services/api ./services/api
COPY services/worker ./services/worker
COPY services/pipeline/ecommerce_ontology_pipeline/__init__.py ./services/pipeline/ecommerce_ontology_pipeline/__init__.py
COPY services/pipeline/ontology ./services/pipeline/ontology

RUN uv pip install --system --no-cache -e .

EXPOSE 8000

CMD ["uvicorn", "ecommerce_ontology_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
