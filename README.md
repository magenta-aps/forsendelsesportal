# forsendelsesportal

This repo contains the forsendelsesportal code

## Running unit tests

To run unit tests, run the following command:

```
docker exec forsendelsesportal-web bash -c 'coverage run manage.py test --parallel ; coverage combine ; coverage report --show-missing'
```
