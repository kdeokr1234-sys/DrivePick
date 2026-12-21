
FROM python:3.10-slim

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        g++ \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt

RUN pip install --no-cache-dir \
    -r /app/backend/requirements.txt

COPY backend/ /app/backend/


RUN sed -i 's/\r$//' /app/backend/build_native.sh \
    && bash /app/backend/build_native.sh


RUN mkdir -p /app/backend/var

WORKDIR /app/backend/server

EXPOSE 8767

CMD ["python", "-m", "uvicorn", "server:create_app", "--factory", "--host", "0.0.0.0", "--port", "8767", "--workers", "1"]
