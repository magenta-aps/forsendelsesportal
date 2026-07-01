#!/bin/bash

hosts_file="/hosts"

add_hosts=""
# TODO: add more relevant hosts
for hostname in forsendelsesportal-web; do
  if ! grep $hostname $hosts_file; then
    add_hosts+=" $hostname"
  fi
done

if [ ! -z "$add_hosts" ]; then
    echo "127.0.0.1       $add_hosts    # forsendelsesportal hosts" >> $hosts_file
fi
