# forsendelsescenter

This repo contains the Forsendelsescenter code

## Running unit tests

To run unit tests, run the following command:

```
docker exec forsendelsescenter-web bash -c 'coverage run manage.py test --parallel ; coverage combine ; coverage report --show-missing'
```