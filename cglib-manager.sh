#!/bin/sh
# Starts cgLib Manager on Linux:  sh cglib-manager.sh     Options are passed on; see "Read me.txt"
here=$(dirname "$(readlink -f "$0")")
for p in python3 python3.14 python3.13 python3.12 python3.11 python3.10 python3.9; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
        exec "$p" "$here/app/start.pyw" "$@"
    fi
done
text='cgLib Manager needs Python 3.9 or newer. Install the python3 package of your system, then try again.'
echo "$text" >&2
if command -v zenity >/dev/null 2>&1; then zenity --error --text "$text" 2>/dev/null; fi
exit 1
