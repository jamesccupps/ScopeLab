# Phone and laptop access

The console listens on 127.0.0.1 only: by default, only the computer it runs on can open it. To use it from your
phone or laptop, put it on your [Tailscale](https://tailscale.com) network (your *tailnet*): private to your devices,
encrypted, nothing opened to the internet.

## Set it up

1. **Install Tailscale** on the lab's computer and on the phone or laptop, signed in to the same account.
2. **Serve the console on your tailnet** (on the lab's computer, in a terminal):
   ```
   tailscale serve --bg --https=3090 http://127.0.0.1:3090
   ```
   Tailscale prints the address, like `https://my-pc.tail1234.ts.net:3090`. Use **Serve**, never **Funnel** (Funnel
   would put it on the public internet).
3. **Tell the console that address and which devices may use it.** In `.env` in the ScopeLab folder:
   ```
   SCOPELAB_CONSOLE_URLS=https://my-pc.tail1234.ts.net:3090
   SCOPELAB_CONSOLE_TAILNET_DEVICES=100.64.1.2,fd7a:115c:a1e0::1234:5678
   ```
   The second line lists the tailnet addresses (IPv4 and IPv6) of the phones and laptops allowed in;
   `tailscale status` shows each device's IPv4 address, and `tailscale ip -6 <device>` its IPv6. Any other device on
   your tailnet is turned away before the sign-in page.
4. **Restart the console:** `docker compose up -d console` in the ScopeLab folder (or Stop, then Start ScopeLab).

Open the address on your phone and sign in with the same passphrase. The pages fit a phone: the menu button shows the
pages, and the chat list slides in.

## Turning it off

```
tailscale serve --https=3090 off
```

and empty the two lines in `.env` (then restart the console).

## Why it's safe

- The console still listens only on 127.0.0.1; Tailscale Serve, on the same computer, passes your tailnet's requests
  to it.
- The console accepts the tailnet address only because it's listed, and only from the listed devices: it reads the
  address Tailscale adds to each request, and a forged header from a browser doesn't help.
- If you use Tailscale's access controls (ACLs), you can also limit which devices reach port 3090 at all.
