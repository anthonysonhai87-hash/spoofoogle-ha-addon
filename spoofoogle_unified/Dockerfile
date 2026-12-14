FROM ghcr.io/home-assistant/base:3.24 
RUN apk add --no-cache python3 py3-pip nftables iproute2 libpcap
WORKDIR /app
COPY requirements.txt .
RUN pip3 install --no-cache-dir --break-system-packages -r requirements.txt
COPY server.py .
COPY run.sh .
RUN chmod a+x /app/run.sh
CMD [ "/app/run.sh" ]
