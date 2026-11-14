FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml ./
COPY jobmate ./jobmate
RUN pip install .

RUN useradd --create-home app
USER app

EXPOSE 8000
CMD ["uvicorn", "jobmate.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
