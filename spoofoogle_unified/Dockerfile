FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git ffmpeg nftables iproute2 iputils-ping procps \
      libpcap0.8 libpcap0.8-dev libgomp1 libffi-dev libssl-dev \
      build-essential python3-dev pkg-config \
    && rm -rf /var/lib/apt/lists/*

ARG SPOOFOOGLE_UPSTREAM_COMMIT=c0cb7cd9e4dd30c0d603f5bd70b8e6f1a0d364e1
RUN git init /opt/spoofoogle \
    && git -C /opt/spoofoogle remote add origin https://github.com/bskrobek/spoofoogle.git \
    && git -C /opt/spoofoogle fetch --depth=1 origin ${SPOOFOOGLE_UPSTREAM_COMMIT} \
    && git -C /opt/spoofoogle checkout --detach FETCH_HEAD

WORKDIR /app
COPY . /app/
RUN pip install --no-cache-dir -r /opt/spoofoogle/linux/requirements.txt -r /app/requirements.txt \
    && cp /app/ha_assist_native.py /opt/spoofoogle/app/ha_assist_native.py \
    && python3 /app/patch_network_environment.py /opt/spoofoogle/app/network_environment.py \
    && python3 /app/patch_native_engine.py /opt/spoofoogle/app/native_engine.py /opt/spoofoogle/app/offline_bot.py \
    && python3 -m py_compile /opt/spoofoogle/app/native_engine.py /opt/spoofoogle/app/offline_bot.py /app/entrypoint.py /app/native_runtime.py /app/server.py /app/tls_diagnostics.py

RUN chmod 0755 /app/run.sh
CMD ["/bin/sh", "/app/run.sh"]
