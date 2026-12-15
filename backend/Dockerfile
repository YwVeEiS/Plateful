# Plateful backend: Python runtime plus slicer engine (Snapmaker Orca, headless).
# Optionally your own code can be mounted under /code (see start.sh), otherwise the built-in version runs.
# Based on Ubuntu 24.04 because the Orca AppImage is built for it.

ARG ORCA_VERSION=2.4.1

# --- Download the engine, check the checksum against GitHub, unpack -----------------------------
FROM ubuntu:24.04 AS engine
ARG ORCA_VERSION
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates curl jq \
    && rm -rf /var/lib/apt/lists/*
COPY docker/fetch-appimage.sh /usr/local/bin/fetch-appimage.sh
RUN sh /usr/local/bin/fetch-appimage.sh Snapmaker/OrcaSlicer "v$ORCA_VERSION" "Linux_AppImage_Ubuntu2404" /opt/orca

# --- HMS texts of Bambu printers from Bambu Studio (AGPL-3.0, see THIRD_PARTY.md), compacted ---------
FROM ubuntu:24.04 AS hms
RUN apt-get update && apt-get install --no-install-recommends -y ca-certificates python3 \
    && rm -rf /var/lib/apt/lists/*
COPY docker/build-hms.py /usr/local/bin/build-hms.py
RUN python3 /usr/local/bin/build-hms.py /opt/hms

# --- Laufzeit ---------------------------------------------------------------------------
FROM ubuntu:24.04
ARG ORCA_VERSION
ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 LC_ALL=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    DATA_DIR=/data \
    PORT=8321 \
    TZ=UTC \
    ORCA_BIN=/opt/orca/AppRun \
    ORCA_PROFILES=/opt/orca/resources/profiles \
    ORCA_VERSION=$ORCA_VERSION \
    HMS_DIR=/opt/hms
# Libraries Orca loads even without a display (GTK/WebKit/GL), plus Python and ffmpeg (X1 camera)
RUN apt-get update && apt-get install --no-install-recommends -y \
      ca-certificates tzdata python3 python3-venv \
      libgl1 libglu1-mesa libegl1 libgles2 libosmesa6 \
      libgtk-3-0t64 libwebkit2gtk-4.1-0 libsecret-1-0 libdbus-1-3 libnss3 \
      libgstreamer1.0-0 libgstreamer-plugins-base1.0-0 fonts-dejavu-core \
      ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=engine /opt/orca /opt/orca
COPY --from=hms /opt/hms /opt/hms
WORKDIR /app
COPY requirements.txt ./
RUN python3 -m venv /opt/venv && pip install --no-cache-dir -r requirements.txt
ARG VERSION=dev
ENV PLATEFUL_VERSION=$VERSION
COPY start.sh ./start.sh
COPY app ./app
VOLUME /data
EXPOSE 8321
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8321\")}/api/health', timeout=4)"
CMD ["sh", "/app/start.sh"]
