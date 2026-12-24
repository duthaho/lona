ARG HERMES_IMAGE=nousresearch/hermes-agent:v1.1.0
FROM ${HERMES_IMAGE}
USER root
COPY telegram_guard.py /opt/hermes/lona_mail_telegram_guard.py
COPY patch_runtime.py /opt/hermes/lona_mail_patch.py
RUN python /opt/hermes/lona_mail_patch.py
# Compose sets the non-root UID/GID. No daemon or new dependency is installed.
# Bypass upstream s6/bootstrap: it starts extra services and assumes root.
# This gateway runs only the CLI process, with no inbound listener.
USER 1000:1000
ENTRYPOINT ["/opt/hermes/.venv/bin/hermes"]
