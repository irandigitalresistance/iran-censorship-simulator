FROM python:3.11-slim-bookworm AS lab
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 tcpdump ethtool openssl iptables && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
WORKDIR /app
COPY lab ./lab
COPY evidence/*.json ./bundled-evidence/
COPY volunteer/__init__.py volunteer/report.py volunteer/networks.py volunteer/networks.json ./volunteer/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "-m", "lab"]

FROM node:24-bookworm-slim AS analysis
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tshark util-linux procps && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
RUN npm install --global --omit=dev rea-agents@6.7.0
USER node
ENV HOME=/tmp REA_TSHARK_COMMAND=/usr/bin/tshark
ENTRYPOINT ["rea"]
