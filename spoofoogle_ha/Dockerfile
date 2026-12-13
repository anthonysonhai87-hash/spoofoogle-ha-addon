FROM ghcr.io/home-assistant/base:3.24

# Install Python runtime for the HTTP bridge.
RUN apk add --no-cache python3 py3-pip

WORKDIR /app
COPY requirements.txt .
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt

COPY server.py .
COPY run.sh .
RUN chmod a+x /app/run.sh

CMD [ "/app/run.sh" ]
