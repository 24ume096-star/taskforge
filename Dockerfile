# Standardized runner for TaskForge (docker-outside-of-docker).
#
#   docker build -t taskforge-runner .
#   docker run --rm -it -v /var/run/docker.sock:/var/run/docker.sock \
#     -v "$PWD":"$PWD" -w "$PWD" taskforge-runner make reproduce
#
# Mount the working directory at the same path as on the host: Harbor
# bind-mounts trial directories into task containers via the host daemon.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates git make python3 python3-venv docker.io docker-compose-v2 \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'

COPY . /opt/taskforge
RUN python3 -m venv /opt/taskforge-venv \
 && /opt/taskforge-venv/bin/pip install -q -e "/opt/taskforge[harbor,dev]"

ENV PATH=/opt/taskforge-venv/bin:$PATH \
    VENV=/opt/taskforge-venv

CMD ["taskforge", "--help"]
