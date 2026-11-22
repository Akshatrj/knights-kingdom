# Day 3: private remote access

Target: Realme at home → home Wi-Fi → private Tailscale → client at college.
The Realme performs inference. Tailscale uses coordination servers and can use encrypted
relays; this is not a claim that all network infrastructure is self-hosted or cloud-free.
No router forwarding, VPS, cloud AI API, public tunnel or Tailscale Funnel is needed.

1. First establish local inference, auth rejection and USB or Wi-Fi from the phone runbook.
2. Install the official [Tailscale Android app](https://tailscale.com/kb/1079/install-android)
   and official Mac client. Sign into the same private tailnet and approve your own devices.
   Android generally supports one active VPN at a time; another VPN may conflict. Do not
   assume Termux can run a Tailscale daemon/CLI, create TUN devices, or use Tailscale Serve.
3. Check the address shown in the Android Tailscale app. Restrict tailnet access to the intended
   client and TCP 8081 using Tailscale access controls; account defaults may be broader.
4. Manually try binding to the phone's tailnet IPv4 address. This is an experiment: the Android
   VPN app's inbound routing and binding behavior must be validated on the actual phone.

```sh
# Phone; replace with the address displayed by its Tailscale app.
bash scripts/stop-server.sh
LLM_HOST=100.101.102.103 LLM_ALLOW_NETWORK=1 bash scripts/start-server.sh
```

If binding that virtual address fails, a deliberate `LLM_HOST=0.0.0.0 LLM_ALLOW_NETWORK=1`
retry may work, but also exposes the protected port on Wi-Fi interfaces. The lifecycle first
checks actual auth on loopback, then starts the opted-in network bind and repeats it. Keep the
key private, use trusted Wi-Fi, stop the process after the experiment. Do not treat binding
success as proof of reachability or that LAN traffic is encrypted.

```sh
# Mac, after securely transferring the phone key as described in the runbook.
export LLM_KEYFILE="$HOME/.config/junkyard-edge/realme-key"
export LLM_HOST=100.101.102.103
python3 -m edge.client --health
python3 -m edge.client --auth-check
python3 -m edge.client 'Reply briefly: which device performs inference? /no_think'
```

5. Move the Mac to a truly different internet connection; a same-Wi-Fi tailnet request is
   not an 800 km remote-path test. Repeat health, 401/401/200 checks and a request. Record
   endpoint, model, latency, client network and phone state; omit keys and private prompts.
6. Test screen on/off, idle intervals, Wi-Fi reconnection and app switching. Android/Realme
   may terminate background work despite the network staying connected. Observe rather than
   disabling phantom-process limits or security safeguards. No boot persistence until manual
   reliability has been demonstrated; it is not implemented by this first-run profile.
7. If the connection fails, check both app states, tailnet grants, VPN conflicts, school network
   restrictions and direct/relay status in the clients. [Connection types](https://tailscale.com/kb/1257/connection-types)
   explains relay fallback. Do not claim it will work on every college network.

Backup: run the same authenticated API over USB with loopback, or explicitly opted-in same-Wi-Fi.
After remote testing, stop and restart with `LLM_HOST=127.0.0.1` and no network opt-in.
