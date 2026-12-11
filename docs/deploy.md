# Deploy: nginx + systemd + TLS

Assumes the MCP server runs on the **edge-hub** node (or any node reachable by the client) and
that the other nodes are reachable from it over SSH.

## 1. Install

```bash
sudo useradd -r -m -d /home/deploy deploy   # if not present
sudo mkdir -p /opt/fleet-sre-mcp
sudo cp -a ./* /opt/fleet-sre-mcp/
cd /opt/fleet-sre-mcp
sudo python3 -m venv /opt/fleet-sre-mcp-venv
sudo /opt/fleet-sre-mcp-venv/bin/pip install -r requirements.txt
sudo cp server/config.example.yaml server/config.yaml   # then edit
```

## 2. SSH keys

The service user needs passwordless SSH to every node:

```bash
sudo -u deploy ssh-keygen -t ed25519 -N "" -f /home/deploy/.ssh/id_ed25519
sudo -u deploy ssh-copy-id deploy@203.0.113.11
# repeat for .12 / .13, or route via the hub with `jump:`
```

## 3. Path token

```bash
TOKEN="$(openssl rand -hex 10)"
echo "$TOKEN"   # e.g. 53ea253d4a376f6d → URL becomes /ops-53ea253d4a376f6d/mcp
```

Put it in the systemd unit env (below) and in nginx.

## 4. systemd

Copy `examples/systemd/fleet-mcp.service` to `/etc/systemd/system/`, set `FLEET_PATH_TOKEN`,
then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now fleet-mcp
systemctl status fleet-mcp
```

## 5. nginx reverse proxy

```nginx
location = /ops-<TOKEN>/ { return 404; }          # hide the bare prefix
location /ops-<TOKEN>/ {
    proxy_pass http://127.0.0.1:8766/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 600s;
    add_header Cache-Control "no-store" always;
}
```

`nginx -t && systemctl reload nginx`.

## 6. TLS

Use certbot or your edge's existing TLS termination. The Streamable HTTP transport is plain
HTTP; terminate TLS at nginx:

```bash
sudo certbot --nginx -d mcp.example.com
```

## 7. Verify

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://mcp.example.com/            # 404
curl -s -o /dev/null -w '%{http_code}\n' https://mcp.example.com/ops-<TOKEN>/mcp   # MCP endpoint
```

From a Python MCP client, `list_tools()` should return 12 tools, each with
`readOnlyHint=True, destructiveHint=False`.