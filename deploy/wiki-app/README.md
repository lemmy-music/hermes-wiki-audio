# wiki-app — statisches Frontend (Dockge-Stack)

Liegt auf LXC115 (`docker-swarm`) unter `/opt/dockge/stacks/wiki-app` und serviert
`/root/wiki-audio/app` über nginx:alpine auf Port **8083**.

```text
/opt/dockge/stacks/wiki-app/
├── compose.yaml     # nginx:alpine, container_name wiki-app, 8083:80
├── nginx.conf       # kein Caching (no-cache), /healthz
└── web/             # Kopie von app/ (index.html, style.css, *.js)
```

## Deploy

```bash
cd /root/wiki-audio
scp app/index.html app/style.css app/config.js app/api.js app/player.js app/app.js \
    docker-swarm:/opt/dockge/stacks/wiki-app/web/
scp deploy/wiki-app/compose.yaml deploy/wiki-app/nginx.conf docker-swarm:/opt/dockge/stacks/wiki-app/
ssh docker-swarm 'chmod 644 /opt/dockge/stacks/wiki-app/web/*; cd /opt/dockge/stacks/wiki-app && docker compose up -d'
```

## Prüfen

```bash
ssh docker-swarm 'docker ps --filter name=wiki-app'
curl -I http://192.168.2.10:8083/
```

* Seite: <http://192.168.2.10:8083>
* Health: <http://192.168.2.10:8083/healthz>
