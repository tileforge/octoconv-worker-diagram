FROM python:3.12-slim-trixie AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates tini libseccomp2 libstdc++6 openjdk-21-jre-headless graphviz \
    librsvg2-bin fonts-dejavu-core fonts-liberation fontconfig \
    && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:71972b58fe9208a78bbed614c806042b8404ca5f24022581d986bd9a1cc9463e https://repo.maven.apache.org/maven2/net/sourceforge/plantuml/plantuml/1.2026.10/plantuml-1.2026.10.jar /opt/diagram/plantuml.jar
RUN chmod 0444 /opt/diagram/plantuml.jar
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt && pip check
ENV PYTHONPATH=/app/src HOME=/tmp
USER nobody

FROM runtime
COPY schema/ schema/
COPY src/ src/
ENTRYPOINT ["/usr/bin/tini", "-s", "--", "python", "-m", "octoconv_worker_diagram"]
