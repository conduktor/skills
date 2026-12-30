# Deploy Conduktor

## Agent workflow

For a local install, check `docker compose version` and whether a previous installation or another process already uses the host ports. Reuse the user's existing project when updating it. Leave unrelated services running.

| Goal | Start one local stack |
|---|---|
| Try Console with Redpanda, Schema Registry and simulated traffic | `docker compose -f oci://conduktor/demo up -d --wait` |
| Connect Console to existing Kafka | `docker compose -f oci://conduktor/demo:console up -d --wait` |
| Try Gateway | Follow [Gateway Community Edition](gateway-community-edition.md). Neither Console stack includes Gateway. |

Both Console setups use port 8080. The demo also uses 19092 and 18081. For port conflicts, custom settings or Compose without OCI support, use the [editable files](#editable-compose-files).
Verify `curl -fsS http://127.0.0.1:8080/api/health/ready` on the chosen port. Direct the user to http://localhost:8080 to create the first admin account. The demo cluster is `local-kafka`.
Keep the same `-f` argument for `ps`, `logs --tail 40 conduktor-console` and `down`. For example, `docker compose -f oci://conduktor/demo down` stops the demo and keeps its data. Never add `-v` without explicit approval to delete data.

For existing Kafka, use **Settings → Clusters → Add cluster**. Confirm the provider, bootstrap addresses reachable from the container, authentication method and optional Schema Registry URL. For scripted setup, use `CDK_CLUSTERS_0_*`, platform-config `clusters:` or a `KafkaCluster` resource. Console ignores Gateway's `KAFKA_*` variables. Include `kafkaFlavor` with environment ID, cluster ID and cloud API key for Confluent Cloud, or the IAM callback handler for AWS MSK IAM.

For production, confirm Console and/or Gateway, Compose or Helm, authentication (local, LDAP/AD or OIDC), license and external PostgreSQL. Check `kubectl version --client` and `helm version` for Kubernetes. Include SSO, monitoring, health probes and secret handling. Gateway 3.18+ requires `GATEWAY_LICENSE_KEY`. An unlicensed Console runs Community Edition (50 users, 3 clusters, 2 custom alerts, 1 masking policy, no self-service, data quality policies or group permissions). Verify limits at `GET /api/public/info/v1/license`.

For CLI access, set `CDK_BASE_URL` to the actual Console URL and `CDK_API_KEY` from Settings → API Keys or `conduktor token create admin cli` with `CDK_USER` and `CDK_PASSWORD` set. Read the output of `conduktor run whoami` because it exits 0 even on errors. For Gateway, check `curl -f http://localhost:8888/health/ready`.

## Console

### Docker image and ports

- Image: `conduktor/conduktor-console`
- Default port: `8080` (configurable via `CDK_LISTENING_PORT`)
- Runs as non-root user `conduktor` (UID `10001`, GID `10001`); use the numeric IDs in `securityContext`
- Volume: `/var/conduktor` for internal data
- JVM: uses container CGroups limits, 70% of container memory for heap (`-XX:MaxRAMPercentage=70`, override with `CONSOLE_MEMORY_OPTS`)

### Essential environment variables

| Variable | Description | Required |
|---|---|---|
| `CDK_DATABASE_URL` | PostgreSQL connection URL: `postgresql://user:pass@host:5432/dbname` | Yes |
| `CDK_ORGANIZATION_NAME` | Organization name | No (default: `"Conduktor"`) |
| `CDK_ADMIN_EMAIL` | Root admin account email | Yes (Helm); in Docker, the first-run onboarding screen can create it |
| `CDK_ADMIN_PASSWORD` | Root admin password. Min 8 chars, mixed case, number, symbol; a weak one stops Console at startup | With `CDK_ADMIN_EMAIL` |
| `CDK_LICENSE` | License key. Without one, Console runs as Community Edition (see Agent workflow) | No |

Database URL format: `[jdbc:]postgresql://[user[:password]@][[netloc][:port],...][/dbname][?param1=value1&...]`

Alternative: decompose via `CDK_DATABASE_HOSTS_0_HOST`, `CDK_DATABASE_HOSTS_0_PORT`, `CDK_DATABASE_NAME`, `CDK_DATABASE_USERNAME`, `CDK_DATABASE_PASSWORD`. The older `CDK_DATABASE_HOST`/`_PORT` still work but are deprecated.

### Editable Compose files

Use a new, empty directory. For the demo run `curl -fsSL https://releases.conduktor.io/quick-start -o compose.yaml`. For an existing Kafka cluster run `curl -fsSL https://releases.conduktor.io/console -o compose.yaml`. Only continue after a successful download.
Set `CONDUKTOR_CONSOLE_PORT` in that directory's `.env` if needed. The demo also supports `CONDUKTOR_KAFKA_PORT` and `CONDUKTOR_SCHEMA_REGISTRY_PORT`. Use `docker compose -f compose.yaml up -d --wait` from that directory and keep using that file to reuse its volumes.
The Console image checks `/api/health/ready` itself. Use that path for readiness and `/api/health/live` for liveness.

## Gateway

### Docker image and ports

- Image: `conduktor/conduktor-gateway` (pin the tag, e.g. `:3.24.0`)
- License required: `GATEWAY_LICENSE_KEY`. Since 3.18, Gateway exits with code 98 (`No license found!`) without it
- Kafka-facing ports: defined per listener (`GATEWAY_LISTENER_<NAME>_PORTS`), e.g. `6969-6974`
- Admin API and probes: port `8888` (`GATEWAY_HTTP_PORT`), health on `/health/live` and `/health/ready` (the old `/health` was removed in 3.21)

### Essential environment variables

Since 3.20, networking is configured per listener with `GATEWAY_LISTENER_<NAME>_*`, where `<NAME>` is alphanumeric (`DEFAULT`, `EXTERNAL`…).

| Variable | Description |
|---|---|
| `KAFKA_BOOTSTRAP_SERVERS` | Comma-separated Kafka brokers (required) |
| `GATEWAY_LICENSE_KEY` | License (required since 3.18) |
| `GATEWAY_SECURITY_MODE` | `GATEWAY_MANAGED` (Gateway authenticates clients) or `KAFKA_MANAGED` (brokers do). Required with listeners |
| `GATEWAY_ACL_ENABLED` | `true`/`false`. Required with listeners; must be `false` in `KAFKA_MANAGED` |
| `GATEWAY_LISTENER_<NAME>_SECURITY_PROTOCOL` | `PLAINTEXT`, `SASL_PLAINTEXT`, `SSL` or `SASL_SSL` |
| `GATEWAY_LISTENER_<NAME>_ROUTING` | `port` (one port per broker) or `sni` (single port, TLS required) |
| `GATEWAY_LISTENER_<NAME>_PORTS` | Port or range, e.g. `6969-6974` (about 2× the broker count) |
| `GATEWAY_LISTENER_<NAME>_ADVERTISED_HOST` | Host returned to clients in metadata; must be reachable by them |
| `GATEWAY_MIN_BROKERID` | Lowest broker ID, for port routing (default `0`) |
| `GATEWAY_USER_POOL_SECRET_KEY` | Base64 256-bit key signing LOCAL service-account tokens on SASL listeners (`openssl rand -base64 32`) |
| `GATEWAY_ADMIN_API_USERS` | Admin API users, default `[{username: admin, password: conduktor, admin: true}]`: change it |
| `GATEWAY_SECURED_METRICS` | Require auth on `/metrics` (default `true`); the admin API is always authenticated |

Gateway 3.23 **removed** the legacy network variables `GATEWAY_PORT_START`, `GATEWAY_PORT_COUNT`, `GATEWAY_BIND_HOST`, `GATEWAY_HOST`, `GATEWAY_ADVERTISED_HOST`, `GATEWAY_ADVERTISED_SNI_PORT`, `GATEWAY_ADVERTISED_HOST_PREFIX`, `GATEWAY_ROUTING_MECHANISM`, `GATEWAY_SECURITY_PROTOCOL`, `GATEWAY_SSL_CLIENT_AUTH`, `GATEWAY_SNI_HOST_SEPARATOR` and `GATEWAY_TENANT_IN_HOSTNAME`: if any is set, Gateway exits 255 and lists them (`The following environment variables are no longer supported: …`). If you set `GATEWAY_NETWORK_MAX_CONNECTIONS`, note that Gateway 3.24+ defaults `GATEWAY_NETWORK_OVERLOAD_PROTECTION_MODE` to `DRY_RUN` (report-only); set `ENFORCE` to reject excess connections. Values are case-sensitive: `enforce` exits 255.

Kafka authentication (when Kafka requires auth):

| Variable | Description |
|---|---|
| `KAFKA_SECURITY_PROTOCOL` | `PLAINTEXT`, `SASL_PLAINTEXT`, `SASL_SSL`, `SSL` |
| `KAFKA_SASL_MECHANISM` | `PLAIN`, `SCRAM-SHA-256`, `SCRAM-SHA-512`, etc. |
| `KAFKA_SASL_JAAS_CONFIG` | Full JAAS config string |

### Docker Compose example

```yaml
services:
  conduktor-gateway:
    image: conduktor/conduktor-gateway:3.24.0
    ports:
      - "6969-6974:6969-6974"   # Kafka listener ports
      - "8888:8888"             # admin API and health
    environment:
      KAFKA_BOOTSTRAP_SERVERS: kafka1:9092,kafka2:9092
      GATEWAY_LICENSE_KEY: "${GATEWAY_LICENSE_KEY}"
      GATEWAY_SECURITY_MODE: GATEWAY_MANAGED
      GATEWAY_ACL_ENABLED: "false"          # dev only
      GATEWAY_LISTENER_DEFAULT_SECURITY_PROTOCOL: PLAINTEXT
      GATEWAY_LISTENER_DEFAULT_ROUTING: port
      GATEWAY_LISTENER_DEFAULT_PORTS: "6969-6974"
      GATEWAY_LISTENER_DEFAULT_ADVERTISED_HOST: localhost
      GATEWAY_ADMIN_API_USERS: '[{username: admin, password: change_me, admin: true}]'
```

A PLAINTEXT listener can't host virtual clusters or LOCAL service accounts. For those, use `SASL_PLAINTEXT` (`SASL_SSL` in production), `GATEWAY_ACL_ENABLED: "true"` and a `GATEWAY_USER_POOL_SECRET_KEY`.

### Routing (port vs SNI)

- **Port routing** (`GATEWAY_LISTENER_<NAME>_ROUTING=port`): one port per broker, mapped in order from `GATEWAY_MIN_BROKERID`. Publish the whole range. Non-sequential broker IDs (100, 200, 300) would need a range covering 100–300, so use SNI instead.
- **SNI routing** (`…_ROUTING=sni`): a single port, routed on the TLS SNI hostname. It needs `SSL`/`SASL_SSL`, a wildcard certificate, and DNS for each broker host (`…_ADVERTISED_HOST_PATTERN`, e.g. `broker-{{nodeId}}.kafka.example.com`). Follow the docs' SNI routing tutorial.

### Security checklist

1. Load `GATEWAY_LICENSE_KEY` from a secret, not inline
2. Change the default `GATEWAY_ADMIN_API_USERS` credentials
3. SASL listeners with LOCAL service accounts: set a strong `GATEWAY_USER_POOL_SECRET_KEY` and keep it secret
4. `GATEWAY_ACL_ENABLED: "true"` outside dev in `GATEWAY_MANAGED`
5. TLS listeners (`SSL`/`SASL_SSL`) for clients in production; TLS to Kafka on untrusted networks

## Combined deployment (Console + Gateway + PostgreSQL)

Put the `postgresql` and `conduktor-console` services and the `conduktor-gateway` service above in one compose file, on the same network and with one `volumes:` block. Kafka must be reachable at `KAFKA_BOOTSTRAP_SERVERS` from that network. To manage Gateway from Console (interceptors, data quality), register Gateway as a cluster in Console and fill its Gateway provider settings (admin API URL and credentials). Console 1.44+ requires Gateway 3.12+.

## Helm / Kubernetes notes

Helm repo: `https://helm.conduktor.io`

```bash
helm repo add conduktor https://helm.conduktor.io
helm repo update
```

**Console chart:**
```bash
helm install console conduktor/console \
  --create-namespace -n conduktor \
  --set config.organization.name="myorg" \
  --set config.admin.email="admin@company.io" \
  --set config.admin.password="Change_me1!" \
  --set config.database.host="postgres-host" \
  --set config.database.port="5432" \
  --set config.database.name="conduktor" \
  --set config.database.username="conduktor" \
  --set config.database.password="change_me" \
  --set config.license="${CDK_LICENSE}"
```

`config.database.name` is mandatory: without it the pod crash-loops on `Missing mandatory database name.` Pin the chart with `--version`; a chart release can lag the latest Console patch.

**Gateway chart** (generates the listener variables from `gateway.listeners` and refuses `aclEnabled: "true"` without an authenticating listener; with a 3.23+ image, chart 3.25+ also refuses legacy network settings):
```bash
helm install gateway conduktor/conduktor-gateway -f values.yaml
```

```yaml
gateway:
  licenseKey: "<license>"        # or gateway.secretRef: a Secret holding GATEWAY_LICENSE_KEY
  securityMode: GATEWAY_MANAGED
  aclEnabled: "true"             # requires SASL or mTLS listener; set "false" for dev PLAINTEXT
  env:
    KAFKA_BOOTSTRAP_SERVERS: "kafka1:9092,kafka2:9092"   # string values only
  # kafka: { brokerIds: ["0-2"] } # required when listeners.internal uses routing: sni
  listeners:
    internal: { securityProtocol: SASL_PLAINTEXT, routing: port, ports: ["9092-9098"] }
    # external: { enable: true, securityProtocol: SASL_SSL, routing: sni, ports: ["9443"], advertisedHost: "kafka.example.com", advertisedHostPattern: "broker-{{nodeId}}.kafka.example.com" }   # also needs top-level tls: { enable: true, keystore: { secretRef: <secret> } }
```

Never put legacy network variables (`GATEWAY_PORT_START`, `GATEWAY_ADVERTISED_HOST`…) in `gateway.env` or use legacy `gateway.portRange.enable: true` / `gateway.preview.listeners: false`: with a 3.23+ image, chart 3.25+ fails at `helm install` (`no longer supports the legacy network configuration`), and Gateway itself exits 255. Full chart reference: `https://github.com/conduktor/conduktor-public-charts`.

You must provide your own PostgreSQL for Console. Conduktor does not ship a database dependency in the Helm chart.

## Connecting to existing Kafka clusters

The `KAFKA_*` env vars below configure Gateway's connection to Kafka. Console reads none of them: it gets its clusters from the UI, `CDK_CLUSTERS_0_*` env vars, `clusters:` in platform-config.yaml, or a `KafkaCluster` resource applied with the CLI.

### Confluent Cloud

Gateway env vars:
```
KAFKA_BOOTSTRAP_SERVERS: pkc-xxxxx.region.aws.confluent.cloud:9092
KAFKA_SECURITY_PROTOCOL: SASL_SSL
KAFKA_SASL_MECHANISM: PLAIN
KAFKA_SASL_JAAS_CONFIG: >
  org.apache.kafka.common.security.plain.PlainLoginModule required
  username="<cluster-api-key>" password="<cluster-api-secret>";
```

Console cluster entry in platform-config.yaml. This is not a CLI resource: with `conduktor apply`, a cluster is a `kind: KafkaCluster` (`apiVersion: v2`) with `properties` as a map, `schemaRegistry.type: ConfluentLike` and `security.type: BasicAuth`. `conduktor template KafkaCluster` prints the shape.
```yaml
clusters:
  - id: confluent-prod
    name: "Confluent Prod"      # required: Console won't start without it
    bootstrapServers: pkc-xxxxx.region.aws.confluent.cloud:9092
    properties: |
      security.protocol=SASL_SSL
      sasl.mechanism=PLAIN
      sasl.jaas.config=org.apache.kafka.common.security.plain.PlainLoginModule required username="<api-key>" password="<api-secret>";
    kafkaFlavor:
      type: Confluent
      key: "<cloud-api-key>"
      secret: "<cloud-api-secret>"
      confluentEnvironmentId: "<env-id>"
      confluentClusterId: "<cluster-id>"
    schemaRegistry:
      url: https://psrc-xxxxx.region.aws.confluent.cloud
      security:
        username: "<sr-api-key>"
        password: "<sr-api-secret>"
```

### AWS MSK with IAM

```
KAFKA_BOOTSTRAP_SERVERS: b-1.mycluster.xxxxx.kafka.region.amazonaws.com:9098
KAFKA_SECURITY_PROTOCOL: SASL_SSL
KAFKA_SASL_MECHANISM: AWS_MSK_IAM
KAFKA_SASL_JAAS_CONFIG: software.amazon.msk.auth.iam.IAMLoginModule required;
KAFKA_SASL_CLIENT_CALLBACK_HANDLER_CLASS: io.conduktor.aws.IAMClientCallbackHandler
```

### AWS MSK with SCRAM

```
KAFKA_BOOTSTRAP_SERVERS: b-1.mycluster.xxxxx.kafka.region.amazonaws.com:9096
KAFKA_SECURITY_PROTOCOL: SASL_SSL
KAFKA_SASL_MECHANISM: SCRAM-SHA-512
KAFKA_SASL_JAAS_CONFIG: >
  org.apache.kafka.common.security.scram.ScramLoginModule required
  username="<user>" password="<password>";
```

### Aiven / mTLS

```
KAFKA_BOOTSTRAP_SERVERS: kafka-xxxxx.aivencloud.com:12345
KAFKA_SECURITY_PROTOCOL: SSL
KAFKA_SSL_TRUSTSTORE_LOCATION: /certs/truststore.jks
KAFKA_SSL_TRUSTSTORE_PASSWORD: <password>
KAFKA_SSL_KEYSTORE_LOCATION: /certs/keystore.jks
KAFKA_SSL_KEYSTORE_PASSWORD: <password>
```

### SSO configuration

When the user wants SSO, add to Console env vars or `platform-config.yaml`:

**LDAP**:
```yaml
sso:
  ldap:
    - name: "corporate-ldap"
      server: "ldap://ldap.company.com:389"
      managerDn: "cn=admin,dc=company,dc=com"
      managerPassword: "${LDAP_PASSWORD}"
      search-base: "ou=users,dc=company,dc=com"
      search-filter: "(uid={0})"
      groups-enabled: true
      groups-base: "ou=groups,dc=company,dc=com"
      groups-filter: "(member={0})"
```

**OAuth2 (Okta, Auth0, etc.)**:
```yaml
sso:
  oauth2:
    - name: "okta"
      client-id: "${OAUTH_CLIENT_ID}"
      client-secret: "${OAUTH_CLIENT_SECRET}"
      openid:
        issuer: "https://company.okta.com"
      scopes: [openid, profile, email]
```

Callback URL: `http(s)://<console-host>:<port>/oauth/callback/<config-name>`

## Common mistakes

| Mistake | Fix |
|---|---|
| Weak `CDK_ADMIN_PASSWORD` | Console refuses to start (`Password must contain at least 8 characters…` in the logs). Use 8+ chars with upper, lower, digit and symbol |
| PostgreSQL not ready when Console starts | Console exits. Use `depends_on: {postgresql: {condition: service_healthy}}` with a `pg_isready` healthcheck, plus `restart` |
| No `GATEWAY_LICENSE_KEY` | Gateway 3.18+ exits 98 (`No license found!`) |
| Legacy network vars (`GATEWAY_PORT_START`…), including in Helm `gateway.env` or `gateway.portRange` | Removed in Gateway 3.23 (exit 255). Use `GATEWAY_LISTENER_<NAME>_*` / `gateway.listeners` only |
| Helm `gateway.aclEnabled: "true"` with only `PLAINTEXT` listeners | The chart fails validation (`gateway.aclEnabled is true but no listener supports authentication`), and has since multi-listener chart 3.21. Use `SASL_PLAINTEXT`/`SASL_SSL`, `SSL` with `sslClientAuth: REQUIRE`, or `aclEnabled: "false"` in dev |
| Default Gateway admin credentials | `GATEWAY_ADMIN_API_USERS` defaults to `admin/conduktor`; change it before exposing Gateway |
| Advertised host not reachable by clients | Set `GATEWAY_LISTENER_<NAME>_ADVERTISED_HOST` (Helm: `advertisedHost`) to the name clients resolve |
| Port routing with non-sequential broker IDs | IDs 100/200/300 need ports for the whole 100–300 range from `GATEWAY_MIN_BROKERID`; use SNI routing |
| Helm Console install without `config.database.name` | CrashLoopBackOff on `Missing mandatory database name.` |
| Precedence between config file and env vars | Env vars override `platform-config.yaml`. Console secrets accept a `_FILE` suffix (e.g. `CDK_LICENSE_FILE=/run/secrets/license`); Gateway has no `_FILE` support (`GATEWAY_ENV_FILE` instead) |
| Port occupied | Keep the listener running. Use the editable file with a free host port and report the actual URL. |
| `java.net.UnknownHostException: postgresql` on Docker Desktop | Check the database and network first. If the project needs a fresh network, use its original Compose reference for `down` then `up -d --wait`. A restart reuses the network. |
