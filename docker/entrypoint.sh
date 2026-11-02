#!/bin/bash

# SPDX-FileCopyrightText: 2026 Magenta ApS <info@magenta.dk>
#
# SPDX-License-Identifier: MPL-2.0

set -e
MAKE_MIGRATIONS=${MAKE_MIGRATIONS:=false}
MIGRATE=${MIGRATE:=false}
LOAD_FIXTURES=${LOAD_FIXTURES:=false}
TEST=${TEST:=false}
MAKEMESSAGES=${MAKEMESSAGES:=false}
CREATE_USER_GROUPS=${CREATE_USER_GROUPS:=false}
CREATE_DUMMY_USERS=${CREATE_DUMMY_USERS:=false}
CREATE_DUMMY_DATA=${CREATE_DUMMY_DATA:=false}
CREATE_CACHE_TABLE=${CREATE_CACHE_TABLE:=false}
CREATE_DUMMY_ADMIN=${CREATE_DUMMY_ADMIN:=false}
#
python manage.py wait_for_db

if [ "${MAKE_MIGRATIONS,,}" = true ]; then
  echo 'generating migrations'
  python manage.py makemigrations --no-input
fi
if [ "${MIGRATE,,}" = true ]; then
  echo 'running migrations'
  python manage.py migrate
fi
if [ "${LOAD_FIXTURES,,}" = true ]; then
  echo 'loading fixtures'
  python manage.py load_templates
fi
#
#
if [ "${CREATE_USER_GROUPS,,}" = true ]; then
  echo 'creating groups'
  python manage.py create_groups
fi
if [ "${CREATE_DUMMY_ADMIN,,}" = true ]; then
  echo 'creating superuser'
  python manage.py create_user admin admin adminsen --password admin --is_superuser --email admin@nassiussivik.gl
fi
if [ "${CREATE_DUMMY_USERS,,}" = true ]; then
  echo 'creating test users'
  python manage.py create_user test tester testersen --password test --email test@nassiussivik.gl
  python manage.py create_user eskat eskat eskat --api-key eskat --email eskat@nassiussivik.gl --groups caseworker --no-totp
  python manage.py create_user sagsbehandler sagsbehandler sagsbehandler --password sagsbehandler --email sagsbehandler@nassiussivik.gl --groups caseworker --no-totp
  python manage.py create_user reader reader reader --password reader --email reader@nassiussivik.gl --groups reader --no-totp
  python manage.py create_user editor editor editor --password editor --email editor@nassiussivik.gl --groups editor --no-totp
  python manage.py create_user sender sender sender --password sender --email sender@nassiussivik.gl --groups mass_sender --no-totp
  python manage.py create_user administrator administrator administrator --password administrator --email administrator@nassiussivik.gl --groups administrator --no-totp
  python manage.py create_user approver1 approver1 approver1 --password approver1 --email approver1@nassiussivik.gl --groups approver --no-totp
  python manage.py create_user approver2 approver2 approver2 --password approver2 --email approver2@nassiussivik.gl --groups approver --no-totp
fi
if [ "${CREATE_DUMMY_DATA,,}" = true ]; then
  echo 'creating dummy data'
  python manage.py create_dummy_data
fi


if [ "${CREATE_CACHE_TABLE,,}" = true ]; then
python manage.py createcachetable
fi

if [ "${MAKEMESSAGES,,}" = true ]; then
  echo 'making messages'
  python manage.py extendedmakemessages --locale=kl --locale=da --keep-header --no-fuzzy-matching --no-obsolete --add-location file
  python manage.py extendedmakemessages --locale=kl --locale=da --keep-header --no-fuzzy-matching --no-obsolete --add-location file --domain djangojs
  python manage.py compilemessages --locale=da --locale=kl --verbosity=2
fi

if [ "${TEST,,}" = true ]; then
  echo 'running tests'
  coverage run manage.py test
  coverage combine
  coverage report --show-missing
fi

if [ $ECHO_INTERFACE ]; then
    echo "Interface: $ECHO_INTERFACE"
fi
exec "$@"
