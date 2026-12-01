FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
ENV DB_PATH=/data/basil.db EMAIL_MODE=mock
VOLUME /data
EXPOSE 8000
# One process only: the scheduler runs inside it. Do not scale to multiple workers/replicas.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
