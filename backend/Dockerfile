FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd --create-home appuser && mkdir -p /data && chown -R appuser /app /data
USER appuser

ENV CA_DATA_DIR=/data
EXPOSE 8000
# Apply migrations, then serve. On first start the app seeds the admin user and
# (if CA_AUTO_SEED_DEMO=true and no datasets exist) the clearly-labelled synthetic demo data.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers"]
