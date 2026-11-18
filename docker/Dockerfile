# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

FROM python:3.15

ENV SUPERCRONIC_URL=https://github.com/aptible/supercronic/releases/download/v0.2.27/supercronic-linux-amd64 \
    SUPERCRONIC=supercronic-linux-amd64 \
    SUPERCRONIC_SHA1SUM=7dadd4ac827e7bd60b386414dfefc898ae5b6c63\
    PYTHONUNBUFFERED=1

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN mkdir /app && \
    mkdir /static && \
    mkdir /log && \
    mkdir -p /storage && \
    mkdir -p /tmp/storage-test && \
    #gid/uid from salt
    groupadd --gid 75210 --system forsendelsesportal && \
    groupadd --gid 75100 --system certificate_exporter && \
    useradd --uid 75210 --no-log-init --create-home --system --gid forsendelsesportal --groups certificate_exporter forsendelsesportal && \
    chown -R forsendelsesportal:forsendelsesportal /static /storage /log /tmp/storage-test

# libreoffice directories
RUN mkdir -p /home/forsendelsesportal/.cache/fontconfig /home/forsendelsesportal/.cache/dconf /home/forsendelsesportal/.config/libreoffice && \
    chown -R forsendelsesportal /home/forsendelsesportal/.cache/fontconfig /home/forsendelsesportal/.cache/dconf /home/forsendelsesportal/.config/libreoffice

# supercronic
RUN curl -fsSLO "$SUPERCRONIC_URL" && \
    echo "${SUPERCRONIC_SHA1SUM}  ${SUPERCRONIC}" | sha1sum -c - && \
    chmod +x "$SUPERCRONIC" && \
    mv "$SUPERCRONIC" "/usr/local/bin/${SUPERCRONIC}" && \
    ln -s "/usr/local/bin/${SUPERCRONIC}" /usr/local/bin/supercronic

COPY ./docker/postgresql.gpg /etc/apt/trusted.gpg.d/postgresql.gpg
# hadolint ignore=DL3008
RUN sh -c 'echo "deb http://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" > /etc/apt/sources.list.d/pgdg.list' && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
        gettext graphviz libxmlsec1-dev xmlsec1 libssl-dev libsasl2-dev postgresql-client-common postgresql-client-16 logrotate \
        libreoffice-writer-nogui libreoffice-java-common fonts-liberation fonts-crosextra-carlito default-jre && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
COPY mypy.ini /app/mypy.ini


RUN pip install --no-cache-dir -r /app/requirements.txt

ARG COMMIT_TAG
ENV COMMIT_TAG=${COMMIT_TAG:-HEAD}

COPY ./docker/entrypoint.sh /entrypoint.sh
COPY --chown=forsendelsesportal:forsendelsesportal ./forsendelsesportal /app
RUN chown forsendelsesportal:forsendelsesportal /app
USER 75210
EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
WORKDIR /app
RUN django-admin compilemessages --locale=da --locale=kl --verbosity=1
#
## Compress css & js in the image. Needs DJANGO_DEBUG=False
COPY --chown=forsendelsesportal:forsendelsesportal ./dev-environment/forsendelsesportal.env forsendelsesportal.env
RUN set -a && \
    . forsendelsesportal.env && \
    export DJANGO_DEBUG=False && \
    set +a && \
    python manage.py collectstatic --verbosity=0 --no-input --clear && \
    python manage.py compress --verbosity=1 --force && \
    rm forsendelsesportal.env

CMD ["gunicorn","-b","0.0.0.0:8000","project.asgi:application","-w","4","-k","uvicorn.workers.UvicornWorker","--timeout","120","--error-logfile","-","--capture-output"]
