FROM docker:28-cli AS docker-cli

FROM python:3.11-slim-bookworm AS python-runtime
ENV PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1

FROM python-runtime AS worker
COPY worker-requirements.txt /tmp/requirements.txt
RUN python -m pip install --only-binary=:all: -r /tmp/requirements.txt
COPY decision_layer /usr/local/lib/python3.11/site-packages/decision_layer
USER 10001:10001
ENTRYPOINT ["/usr/local/bin/python", "-I", "-B", "/usr/local/lib/python3.11/site-packages/decision_layer/methods/isolated_worker.py"]

FROM python-runtime AS broker
COPY decision_layer /usr/local/lib/python3.11/site-packages/decision_layer
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
ENTRYPOINT ["/usr/local/bin/python", "-I", "-B", "-m", "decision_layer.demo.isolated_broker"]

FROM python-runtime AS app
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --only-binary=:all: -r /tmp/requirements.txt
COPY decision_layer /usr/local/lib/python3.11/site-packages/decision_layer
WORKDIR /project
ENTRYPOINT ["/usr/local/bin/python", "-m", "uvicorn", "decision_layer.console:create_console", "--factory", "--host", "0.0.0.0", "--port", "8000"]
