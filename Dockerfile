FROM ghcr.io/xtls/xray-core:26.11.9@sha256:9812e382e229e9ed63fd179bf1a4e3fe244c12ff3ae4fd8128745d79c87575ab AS xray
FROM python:3.11-slim-bookworm AS lab
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      iproute2 tcpdump ethtool openssl iptables openssh-server curl procps iputils-ping \
    && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete \
    && rm -f /etc/ssh/ssh_host_* && mkdir -p /run/sshd && chmod 700 /root \
    && useradd --uid 10001 -m -s /bin/bash -p '*' lab
COPY --from=xray /usr/local/bin/xray /usr/local/bin/xray
WORKDIR /app
COPY lab ./lab
COPY extensions ./extensions
COPY evidence/review/*.json ./evidence/review/
COPY evidence/*.json ./bundled-evidence/
COPY evidence/access-methods/ ./evidence/access-methods/
COPY volunteer/__init__.py volunteer/report.py volunteer/networks.py volunteer/networks.json ./volunteer/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "-m", "lab"]

FROM node:24-bookworm-slim AS analysis
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends tshark util-linux procps && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
RUN npm install --global --omit=dev rea-agents@6.7.0
USER node
ENV HOME=/tmp REA_TSHARK_COMMAND=/usr/bin/tshark
ENTRYPOINT ["rea"]
