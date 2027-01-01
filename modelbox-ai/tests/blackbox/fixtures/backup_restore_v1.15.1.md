### Back up

```bash
docker compose -f docker/docker-compose.appliance.yml exec -T postgres-db \
  pg_dump -U modelbox -d modelbox_metadata > modelbox-$(date +%F).sql
```

### Restore

```bash
docker compose --env-file .env -f docker/docker-compose.appliance.yml down
docker volume rm modelbox_pgdata
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d postgres-db
docker compose --env-file .env -f docker/docker-compose.appliance.yml exec -T postgres-db \
  psql -U modelbox -d modelbox_metadata < modelbox-2026-09-02.sql
docker compose --env-file .env -f docker/docker-compose.appliance.yml up -d
```

Then verify the revision matches the release you are running:

```bash
docker compose -f docker/docker-compose.appliance.yml exec -T postgres-db \
  psql -U modelbox -d modelbox_metadata -tAc \
  "SELECT version_num FROM alembic_version"
```
