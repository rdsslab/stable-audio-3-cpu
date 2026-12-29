# Stable Audio 3 en CPU (ruta LiteRT/TFLite del repositorio oficial), con CLI y API HTTP.
# Código de origen: https://github.com/Stability-AI/stable-audio-3 (optimized/tflite)
# Los modelos NO van dentro de la imagen: se descargan en /data la primera vez.

# Commit del repositorio oficial con el que se probó esta imagen.
ARG SA3_REF=4007b6f2987bcb760626c2b4ae3e3541753984e9

# --- Etapa 1: descargar el código oficial y quedarse con optimized/tflite + LICENSE ---
FROM python:3.11-slim AS fuente
ARG SA3_REF
ADD https://github.com/Stability-AI/stable-audio-3/archive/${SA3_REF}.tar.gz /tmp/sa3.tar.gz
RUN mkdir /opt/sa3 \
 && tar -xzf /tmp/sa3.tar.gz -C /opt/sa3 --strip-components=3 --wildcards '*/optimized/tflite' \
 && tar -xzf /tmp/sa3.tar.gz -C /opt/sa3 --strip-components=1 --wildcards --no-wildcards-match-slash '*/LICENSE'

# --- Etapa 2: imagen final ---
FROM python:3.11-slim
ARG SA3_REF
ARG VERSION=dev

COPY --from=fuente /opt/sa3 /opt/sa3
COPY constraints.txt /tmp/constraints.txt

# /data   -> modelos y cachés (montar un volumen para no volver a descargarlos)
# /salida -> carpeta donde se escriben los WAV (montar una carpeta del anfitrión)
RUN pip install --no-cache-dir -r /opt/sa3/requirements.txt -c /tmp/constraints.txt \
 && rm /tmp/constraints.txt \
 && mkdir -p /data/tflite /data/hf /salida \
 && rm -rf /opt/sa3/models/tflite /opt/sa3/output \
 && ln -s /data/tflite /opt/sa3/models/tflite \
 && ln -s /salida /opt/sa3/output \
 && chmod -R 777 /data /salida

COPY app/ /opt/app/
# Lectura para cualquier usuario, sea cual sea el umask de quien construye.
RUN chmod -R a+rX /opt/app

ENV SA3_REF=${SA3_REF} \
    SA3_IMAGE_VERSION=${VERSION} \
    HF_HOME=/data/hf \
    HOME=/tmp \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /opt/sa3
EXPOSE 8000
# SIGINT hace que Python termine enseguida con "docker stop", también en modo CLI.
STOPSIGNAL SIGINT
ENTRYPOINT ["python", "/opt/app/entrypoint.py"]
