ARG HERMES_IMAGE
FROM ${HERMES_IMAGE}

COPY pyproject.toml README.md /opt/docs-harness/
COPY doc_harness /opt/docs-harness/doc_harness

RUN /usr/bin/python3 -m venv /opt/docs-harness-venv && \
    /opt/docs-harness-venv/bin/python -m pip install --no-cache-dir "PyYAML==6.0.3" "setuptools==80.9.0" && \
    /opt/docs-harness-venv/bin/python -m pip install --no-cache-dir --no-deps --no-build-isolation /opt/docs-harness

COPY --chmod=0755 adapters/hermes/cont-init.d/00-docs-harness-permissions /etc/cont-init.d/00-docs-harness-permissions

WORKDIR /opt/docs-harness
