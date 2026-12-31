FROM python:3.11-slim-bookworm

WORKDIR /app
ENV PYTHONUNBUFFERED=1

# Installed before the code is copied, so a code change does not install everything again.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --no-create-home app && mkdir data && chown app data
USER app

EXPOSE 8010
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8010"]
