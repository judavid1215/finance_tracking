FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Solo las dependencias de ejecución (flask, yfinance), sin las de desarrollo
RUN pip install "yfinance>=0.2" "flask>=3" "cryptography>=42"

COPY src ./src
COPY servir.py backup.py crear_usuario.py resumen.py ./

# La base vive en /app/data (volumen). No definir FINANZAS_DB: con ella
# se desactiva la recuperación desde Dropbox al arrancar.
VOLUME /app/data
EXPOSE 8001

CMD ["python", "servir.py", "8001"]
