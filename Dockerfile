FROM python:3.13-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py pyproject.toml ./
COPY data/ data/
COPY sql/ sql/
COPY out/model.joblib out/metrics.json out/
COPY tests tests/
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
