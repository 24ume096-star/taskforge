FROM ubuntu:24.04

LABEL org.taskforge.repo="https://github.com/pallets/click.git" \
      org.taskforge.base_ref="8.5.1" \
      org.taskforge.base_commit="cf19179e8e2fd54c601378cec9e0d21bb12b6fb1"

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates git less python3 python3-venv \
 && rm -rf /var/lib/apt/lists/* \
 && git config --system --add safe.directory '*'

# The repository at the pinned base commit. Only that commit is fetched, so
# later upstream history (which could contain solutions) is not in the image.
ARG REPO_URL=https://github.com/pallets/click.git
ARG BASE_COMMIT=cf19179e8e2fd54c601378cec9e0d21bb12b6fb1
RUN git init -q /app \
 && git -C /app remote add origin "$REPO_URL" \
 && git -C /app fetch -q --depth 1 origin "$BASE_COMMIT" \
 && git -C /app checkout -q --detach FETCH_HEAD \
 && git -C /app remote remove origin \
 && test "$(git -C /app rev-parse HEAD)" = "$BASE_COMMIT"

RUN python3 -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    VIRTUAL_ENV=/opt/venv

# Test tooling pinned to the versions in the project's own lock file.
RUN pip install flit_core==3.12.0 iniconfig==2.3.0 packaging==26.0 pluggy==1.6.0 pygments==2.20.0 pytest==9.0.2 \
 && pip install --no-deps --no-build-isolation -e /app

WORKDIR /app
