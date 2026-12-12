#!/bin/bash
# Unpack a firmware image and write a triage report: what's inside and what matters for security.
# usage: fw-triage.sh <firmware file> <output dir>      (runs as the unprivileged 'runner' user)
set -u
FW="$1"; OUT="$2"
mkdir -p "$OUT"
EXT="$OUT/extracted"
REPORT="$OUT/report.txt"
exec > >(tee "$REPORT") 2>&1

echo "# Firmware triage: $(basename "$FW")"
echo "sha256: $(sha256sum "$FW" | cut -d' ' -f1)   size: $(stat -c %s "$FW") bytes"
echo "type:   $(file -b "$FW")"
echo

echo "## Unpacking"
if unblob -e "$EXT" -d 10 --report "$OUT/unblob-report.json" "$FW" > "$OUT/unblob.log" 2>&1 && [ -n "$(find "$EXT" -mindepth 1 -print -quit 2>/dev/null)" ]; then
    echo "unblob: done (log: unblob.log, report: unblob-report.json)"
else
    echo "unblob found nothing it could unpack; trying binwalk"
    rm -rf "$EXT"; mkdir -p "$EXT"
    (cd "$EXT" && binwalk -eM -q -C "$EXT" "$FW" > "$OUT/binwalk.log" 2>&1)
    echo "binwalk: done (log: binwalk.log)"
fi
NFILES=$(find "$EXT" -type f 2>/dev/null | wc -l)
echo "files unpacked: $NFILES"
if [ "$NFILES" -eq 0 ]; then
    echo
    echo "Nothing could be unpacked. The image may be encrypted or in a vendor format. Entropy and signatures:"
    binwalk -E -N "$FW" 2>/dev/null | head -20
    binwalk "$FW" 2>/dev/null | head -30
    exit 0
fi
echo

# Root file systems: folders that have etc/ and bin/ or sbin/ or usr/.
mapfile -t ROOTS < <(find "$EXT" -type d -name etc 2>/dev/null | while read -r e; do
    d=$(dirname "$e"); { [ -d "$d/bin" ] || [ -d "$d/sbin" ] || [ -d "$d/usr" ]; } && echo "$d"; done | awk '{ print length, $0 }' | sort -n | cut -d' ' -f2- | head -3)
echo "## Root file systems found: ${#ROOTS[@]}"
for R in "${ROOTS[@]}"; do echo "- ${R#$OUT/}"; done
echo

for R in "${ROOTS[@]}"; do
    echo "## ${R#$OUT/}"
    echo "### System"
    for f in etc/os-release etc/openwrt_release etc/openwrt_version etc/version etc/banner etc/issue etc/build_info etc/sw_version; do
        [ -f "$R/$f" ] && { echo "$f:"; head -8 "$R/$f" | sed 's/^/    /'; }
    done
    bb=$(find "$R" -name busybox -type f 2>/dev/null | head -1)
    [ -n "$bb" ] && echo "busybox: $(strings "$bb" | grep -m1 -o 'BusyBox v[0-9][^ ]*')"
    for lib in libc.so.0 libuClibc ld-musl libc.so.6; do
        found=$(find "$R" -name "${lib}*" 2>/dev/null | head -1); [ -n "$found" ] && echo "C library: ${found#$R/}"
    done
    echo "chip types of programs:"
    find "$R" -type f \( -perm -u+x -o -name '*.so*' \) 2>/dev/null | head -3000 | xargs -r file -b 2>/dev/null \
        | grep '^ELF' | sed -E 's/, (dynamically|statically) linked.*//; s/, BuildID.*//' | sort | uniq -c | sort -rn | head -6 | sed 's/^/   /'

    echo "### Accounts"
    [ -f "$R/etc/passwd" ] && { echo "etc/passwd:"; sed 's/^/    /' "$R/etc/passwd" | head -20; }
    for s in etc/shadow etc/shadow- etc/passwd-; do
        [ -f "$R/$s" ] || continue
        echo "$s:"
        awk -F: '$2 == "" { print "    " $1 ": NO PASSWORD (empty)"; next }
                 $2 !~ /^[*!x]+$/ { print "    " $1 ": password hash " $2 "  (crack with john or hashcat)" }' "$R/$s" | head -20
    done

    echo "### Keys, certificates and secrets"
    find "$R" -type f \( -name '*.pem' -o -name '*.key' -o -name '*.crt' -o -name '*.cer' -o -name '*.p12' -o -name '*.pfx' \
        -o -name 'id_rsa*' -o -name 'id_dsa*' -o -name 'id_ecdsa*' -o -name 'id_ed25519*' -o -name 'authorized_keys' \
        -o -name '*host_key*' -o -name 'dropbear_*' -o -name '*.jks' -o -name '*.keystore' \) 2>/dev/null | head -40 | while read -r k; do
        kind=$(grep -m1 -o -E 'BEGIN [A-Z ]*(PRIVATE KEY|CERTIFICATE)' "$k" 2>/dev/null)
        echo "    ${k#$R/}  ${kind:+[$kind]}"
    done
    echo "possible hard-coded secrets in config and web files:"
    grep -r -I -n -i -E '(passw(or)?d|secret|api[_-]?key|access[_-]?key|token|private[_-]?key)[[:space:]]*[=:][[:space:]]*["'"'"']?[A-Za-z0-9/+_.@!#$%-]{4,}' \
        --exclude='*.js' --exclude='*.css' --exclude='*.json' --exclude='*.svg' \
        "$R/etc" "$R/www" "$R/web" "$R/usr/www" "$R/var" "$R/usr/share" 2>/dev/null | grep -v -i -E 'example|placeholder|\$\{|%s' | cut -c1-220 | head -25 | sed "s|$R/|    |"

    echo "### What starts at boot"
    for f in etc/inittab etc/init.d/rcS etc/rc.local etc/rcS; do
        [ -f "$R/$f" ] && { echo "$f:"; grep -v '^\s*#' "$R/$f" | grep -v '^\s*$' | head -15 | sed 's/^/    /'; }
    done
    [ -d "$R/etc/init.d" ] && echo "init.d scripts: $(ls "$R/etc/init.d" | head -40 | tr '\n' ' ')"
    echo "network services present:"
    for svc in telnetd utelnetd dropbear sshd httpd uhttpd lighttpd boa goahead mini_httpd thttpd nginx miniupnpd upnpd \
               mosquitto tftpd vsftpd proftpd smbd dnsmasq snmpd hostapd mqtt onvif rtsp; do
        p=$(find "$R" -name "$svc*" -type f 2>/dev/null | head -1); [ -n "$p" ] && printf "    %s (%s)\n" "$svc" "${p#$R/}"
    done
    grep -r -l -E 'telnetd|utelnetd' "$R/etc" 2>/dev/null | head -5 | sed "s|$R/|    telnet started from: |"

    echo "### Web interface"
    for w in www web htdocs usr/www usr/share/www var/www; do
        [ -d "$R/$w" ] && echo "    $w: $(find "$R/$w" -type f | wc -l) files; CGI: $(find "$R/$w" -path '*cgi*' -type f | head -15 | sed "s|$R/||" | tr '\n' ' ')"
    done

    echo "### Component versions (look these up for known issues)"
    for pat in 'OpenSSL [0-9][0-9a-z.]*' 'dropbear_[0-9.]*' 'lighttpd/[0-9.]*' 'Boa/[0-9.rc]*' 'GoAhead[- ][0-9.]*' \
               'dnsmasq-[0-9.]*' 'miniupnpd[/ ][0-9.]*' 'mosquitto version [0-9.]*' 'Linux version [0-9][^ ]*' 'curl/[0-9.]*' 'libcurl/[0-9.]*'; do
        v=$(grep -r -a -h -o -m1 -E "$pat" "$R/lib" "$R/usr/lib" "$R/usr/sbin" "$R/sbin" "$R/bin" "$R/usr/bin" 2>/dev/null | sort -u | head -2 | tr '\n' ' ')
        [ -n "$v" ] && echo "    $v"
    done

    echo "### Addresses and URLs hard-coded in configs"
    grep -r -I -h -o -E 'https?://[A-Za-z0-9._~:/?#@!$&()*+,;=%-]{6,}' "$R/etc" "$R/www" "$R/usr/share" 2>/dev/null | sort -u | head -20 | sed 's/^/    /'
    echo
done

KIMG=$(grep -r -a -l -m1 'Linux version' "$EXT" 2>/dev/null | head -1)
[ -n "$KIMG" ] && echo "Kernel: $(grep -a -o -m1 'Linux version [^ ]* ([^)]*)' "$KIMG" | head -1)"
echo
echo "Next: Ghidra (import_binary) on the web server and CGI programs, the sandbox for behaviour (sandbox_run with"
echo "rootfs=<a root above> so the device's own libraries are used), john/hashcat on the password hashes, and"
echo "exploit_search / web_search on the component versions."
