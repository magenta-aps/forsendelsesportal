#!/bin/bash

# Opretter et nyt selvsigneret cert-key par.

openssl req -x509 -newkey rsa:4096 -keyout pitu_client.key.enc -out pitu_client.crt -days 500 -utf8 -subj "/C=DK/ST=Midtjylland/L=Aarhus/O=Magenta ApS/OU=Grønland/CN=Forsendelsesportal/emailAddress=support@magenta.dk" -passout pass:temporary_pass
openssl rsa -in pitu_client.key.enc -out pitu_client.key -passin pass:temporary_pass
rm pitu_client.key.enc

echo "Du skal nu gøre følgende:"
echo "- Kopiér pitu_client.crt ind i salt-repo under forsendelsesportal pillardata, som PITU_CLIENT_CERTIFICATE"
echo "- Kopiér pitu_client.key ind i salt-repo under forsendelsesportal pillardata, som PITU_CLIENT_KEY"
echo "- Registrér pitu_client.crt i Pitu som validt klientcertifikat for systemet PITU:GOV:AKA:nassiussivik -> Internal servers -> Internal TLS certificates"
