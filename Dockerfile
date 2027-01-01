# syntax=docker/dockerfile:1.7
#
# PHI de-identification service image.
#
# Design (see the architecture and design document):
#   * Base: Microsoft Azure Linux Python image from MCR, pinned by digest (patched by Microsoft,
#     no Docker Hub dependency).
#   * Models are downloaded at BUILD time at pinned commits and baked into the image. The running
#     container sets HF_HUB_OFFLINE=1 and needs no outbound internet access.
#   * Runs as a non-root user. No secrets in the image: DEID_SECRET arrives at runtime from
#     Azure Key Vault through a Container Apps secret reference.
#   * DEID_ENV=production by default, so a missing or weak secret stops the app (fail closed).
#
# Build:
#   docker build -t deid:1.0.0 .
#   docker build -t deid:1.0.0-nvidia --build-arg INCLUDE_NVIDIA=true .
# Behind a TLS-inspecting proxy, pass its CA as a BuildKit secret (used only during the build,
# never stored in a layer):
#   docker build --secret id=build_ca,src=/path/to/ca.crt -t deid:1.0.0 .

ARG BASE_IMAGE=mcr.microsoft.com/azurelinux/base/python:3.12@sha256:71a1f5a1821f4c56e45aff52e792ed6c0500631e201cfc140c4c9d22886b29f9

# ---------------------------------------------------------------- build stage
FROM ${BASE_IMAGE} AS build

ARG TORCH_VERSION=2.15.0
ARG INCLUDE_NVIDIA=false
ARG GLINER2_REPO=fastino/gliner2-privacy-filter-PII-multi
ARG GLINER2_REVISION=1cb4166094dc58fa8d836429f060d6c95f62b495
ARG NVIDIA_REPO=nvidia/gliner-PII
ARG NVIDIA_REVISION=bd23e8ef4425fd04e34c5204ab49ffaa706eae79
ARG OPENMED_REPO=OpenMed/OpenMed-PII-SuperClinical-Small-44M-v1
ARG OPENMED_REVISION=a2360d3f42526fc660ac3b2b2301e1c2d94eba61
ARG SPACY_MODEL_VERSION=3.8.0
ARG SPACY_WHEEL_URL=https://github.com/explosion/spacy-models/releases/download/en_core_web_lg-3.8.0/en_core_web_lg-3.8.0-py3-none-any.whl

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/opt/venv/bin:$PATH

# Sets CA variables only when a build CA secret is provided.
RUN printf '%s\n' \
      'if [ -s /run/secrets/build_ca ]; then' \
      '  export PIP_CERT=/run/secrets/build_ca REQUESTS_CA_BUNDLE=/run/secrets/build_ca SSL_CERT_FILE=/run/secrets/build_ca CURL_CA_BUNDLE=/run/secrets/build_ca' \
      'fi' > /usr/local/bin/build-ca-env && python3 -m venv /opt/venv

COPY requirements-runtime.txt /tmp/requirements-runtime.txt
RUN --mount=type=secret,id=build_ca,required=false \
    . /usr/local/bin/build-ca-env && \
    pip install "torch==${TORCH_VERSION}" --index-url https://download.pytorch.org/whl/cpu && \
    pip install -r /tmp/requirements-runtime.txt

# spaCy English model (needed by Presidio's NLP engine for context scoring).
RUN --mount=type=secret,id=build_ca,required=false \
    . /usr/local/bin/build-ca-env && \
    python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" \
        "${SPACY_WHEEL_URL}" "/tmp/en_core_web_lg-${SPACY_MODEL_VERSION}-py3-none-any.whl" && \
    pip install --no-deps "/tmp/en_core_web_lg-${SPACY_MODEL_VERSION}-py3-none-any.whl" && \
    rm -f /tmp/*.whl

# Pinned model snapshots.
COPY scripts/fetch_models.py /tmp/fetch_models.py
RUN --mount=type=secret,id=build_ca,required=false \
    . /usr/local/bin/build-ca-env && \
    if [ "${INCLUDE_NVIDIA}" = "true" ]; then NV="--nvidia --nvidia-repo ${NVIDIA_REPO} --nvidia-rev ${NVIDIA_REVISION}"; else NV=""; fi && \
    python /tmp/fetch_models.py --out /opt/models \
        --gliner2-repo "${GLINER2_REPO}" --gliner2-rev "${GLINER2_REVISION}" \
        --openmed-repo "${OPENMED_REPO}" --openmed-rev "${OPENMED_REVISION}" \
        --spacy-package en_core_web_lg ${NV} && \
    rm -rf /opt/models/*/.cache

# Presidio's URL and email recognizers use tldextract, which otherwise tries to download the
# public suffix list on first use. Cache it at build time so the offline runtime never tries.
RUN --mount=type=secret,id=build_ca,required=false \
    . /usr/local/bin/build-ca-env && \
    TLDEXTRACT_CACHE=/opt/models/tldextract python -c "import tldextract; print(tldextract.extract('mail.example.co.uk'))"

# ---------------------------------------------------------------- runtime stage
FROM ${BASE_IMAGE} AS runtime

ARG INCLUDE_NVIDIA=false
ARG APP_VERSION=1.8.0

LABEL org.opencontainers.image.title="phi-deid" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.description="PHI de-identification service (Presidio, GLiNER2-PII, OpenMed PII)"

# Non-root user without a package install (no network needed in this stage).
RUN echo "deid:x:10001:10001:deid:/home/deid:/sbin/nologin" >> /etc/passwd && \
    echo "deid:x:10001:" >> /etc/group && \
    mkdir -p /home/deid /app && chown 10001:10001 /home/deid

COPY --from=build /opt/venv /opt/venv
COPY --from=build /opt/models /opt/models
# tldextract writes lock files next to its cache, so the app user gets its own writable copy.
COPY --from=build --chown=10001:10001 /opt/models/tldextract /home/deid/.cache/tldextract

WORKDIR /app
COPY --chown=root:root .streamlit/ /app/.streamlit/
COPY --chown=root:root contracts/ /app/contracts/
COPY --chown=root:root deid/ /app/deid/
COPY --chown=root:root streamlit_app.py /app/streamlit_app.py
COPY --chown=root:root samples/ /app/samples/
COPY --chown=root:root docs/how_it_works.md /app/docs/how_it_works.md
COPY --chown=root:root reports/benchmark_synthetic.md /app/reports/benchmark_synthetic.md

ENV PATH=/opt/venv/bin:$PATH \
    HOME=/home/deid \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1 \
    TLDEXTRACT_CACHE=/home/deid/.cache/tldextract \
    TOKENIZERS_PARALLELISM=false \
    OMP_NUM_THREADS=2 \
    DEID_ENV=production \
    DEID_MODELS_DIR=/opt/models \
    DEID_GLINER2_MODEL=/opt/models/gliner2 \
    DEID_NVIDIA_MODEL=/opt/models/nvidia \
    DEID_OPENMED_MODEL=/opt/models/openmed \
    OPENMED_OFFLINE=1 \
    DEID_ALLOWED_ENGINES=rules,gliner2,openmed \
    DEID_VERIFY_ENGINES=openmed \
    DEID_DEFAULT_ENGINES=rules,gliner2 \
    APP_VERSION=${APP_VERSION}

USER 10001:10001
EXPOSE 8501

# Local Docker health check. Azure Container Apps uses the probes defined in infra/main.bicep.
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4).status == 200 else 1)"

CMD ["streamlit", "run", "streamlit_app.py"]
