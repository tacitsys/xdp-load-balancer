FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# 1. Clean old metadata and install core tools
RUN apt-get clean && \
    rm -rf /var/lib/apt/lists/* && \
    apt-get update && apt-get install -y \
    software-properties-common \
    python3-pip \
    iproute2 \
    ethtool \
    curl \
    ca-certificates \
    gnupg \
    python3-bpfcc \
    bpfcc-tools \
    libbpfcc-dev \
    linux-headers-generic

# 2. Install the Docker CLI from Docker's official apt repository
RUN install -m 0755 -d /etc/apt/keyrings && \
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg && \
    chmod a+r /etc/apt/keyrings/docker.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list && \
    apt-get update && \
    apt-get install -y docker-ce-cli

# 3. Install Python dependencies
RUN pip3 install docker --break-system-packages

COPY lb_manager.py .
COPY lb_kernel.c .

ENTRYPOINT ["python3", "lb_manager.py"]