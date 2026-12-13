FROM ghcr.io/home-assistant/base:3.24

# aiohttp 3.11.11 has no Python 3.14 musllinux wheel, so provide a compiler and matching Python headers
# toolchain for pip to build its native extension on Alpine.
RUN apk add --no-cache python3 python3-dev py3-pip build-base

WORKDIR /app
COPY requirements.txt .
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

COPY server.py .
COPY run.sh .
RUN chmod a+x /app/run.sh

CMD [ "/app/run.sh" ]
