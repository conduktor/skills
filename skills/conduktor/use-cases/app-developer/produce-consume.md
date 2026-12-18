# Produce and consume through Conduktor Gateway

## Agent workflow

1. Run `conduktor get Topic --cluster <cluster> -o name` to list topics the user can access
2. Ask which topic to produce to or consume from, and what language (Java, Python, Node.js)
3. Get the Gateway bootstrap address and the client credentials from the user or the platform team. `conduktor get ApplicationInstance <name> -o yaml` only gives the cluster ID and the service account name, not the bootstrap address or any secret.
4. Generate a complete, runnable producer or consumer code snippet with real connection details
5. If the user needs a schema registry, use the real Schema Registry URL and its own credentials. Gateway does not proxy Schema Registry.
6. If the topic is not in the user's namespace, suggest requesting access (see `request-access.md`)

## When to use this

You are an application developer whose team has been given access to Kafka through Conduktor Gateway.
Your platform team has created an Application and ApplicationInstance for you (Self-service).
You need to configure your Kafka clients to produce and consume through Gateway instead of connecting directly to Kafka brokers.

## Connecting your application

### Bootstrap servers point to Gateway

Your Kafka clients MUST connect to Gateway, not to the backing Kafka cluster.

| Setting | Value |
|---|---|
| `bootstrap.servers` | `gateway-host:6969` (NOT `kafka-host:9092`) |

The Gateway port is `6969` by default. Your platform team will provide the exact hostname and port.

### Java producer/consumer config example

**Local service account (SASL_PLAINTEXT + PLAIN):**

```java
Properties props = new Properties();
props.put("bootstrap.servers", "gateway:6969");
props.put("security.protocol", "SASL_PLAINTEXT");
props.put("sasl.mechanism", "PLAIN");
props.put("sasl.jaas.config",
    "org.apache.kafka.common.security.plain.PlainLoginModule required "
    + "username='my-sa' password='my-token';");

// Producer
props.put("key.serializer", "org.apache.kafka.common.serialization.StringSerializer");
props.put("value.serializer", "org.apache.kafka.common.serialization.StringSerializer");
KafkaProducer<String, String> producer = new KafkaProducer<>(props);

// Consumer
props.put("key.deserializer", "org.apache.kafka.common.serialization.StringDeserializer");
props.put("value.deserializer", "org.apache.kafka.common.serialization.StringDeserializer");
props.put("group.id", "click.my-consumer-group");
KafkaConsumer<String, String> consumer = new KafkaConsumer<>(props);
```

**External service account (OAUTHBEARER via OIDC):**

```java
props.put("security.protocol", "SASL_SSL");
props.put("sasl.mechanism", "OAUTHBEARER");
props.put("sasl.jaas.config",
    "org.apache.kafka.common.security.oauthbearer.OAuthBearerLoginModule required "
    + "clientId='my-client-id' clientSecret='my-secret' scope='kafka';");
props.put("sasl.login.callback.handler.class",
    "org.apache.kafka.common.security.oauthbearer.OAuthBearerLoginCallbackHandler");
// Kafka clients 4.x: also start the JVM with
// -Dorg.apache.kafka.sasl.oauthbearer.allowed.urls=https://idp.company.org/oauth2/token
props.put("sasl.oauthbearer.token.endpoint.url", "https://idp.company.org/oauth2/token");
```

### Python (confluent-kafka) config example

```python
from confluent_kafka import Producer, Consumer

config = {
    "bootstrap.servers": "gateway:6969",
    "security.protocol": "SASL_PLAINTEXT",
    "sasl.mechanism": "PLAIN",
    "sasl.username": "my-sa",
    "sasl.password": "my-token",
}

producer = Producer(config)
producer.produce("click.screen-events", key="k1", value="v1")
producer.flush()

consumer = Consumer({**config, "group.id": "click.my-consumer-group", "auto.offset.reset": "earliest"})
consumer.subscribe(["click.screen-events"])
```

### Node.js (kafkajs) config example

```javascript
const { Kafka } = require("kafkajs");

const kafka = new Kafka({
  clientId: "my-app",
  brokers: ["gateway:6969"],
  sasl: {
    mechanism: "plain",
    username: "my-sa",
    password: "my-token",
  },
});

const producer = kafka.producer();
await producer.connect();
await producer.send({ topic: "click.screen-events", messages: [{ value: "hello" }] });

const consumer = kafka.consumer({ groupId: "click.my-consumer-group" });
await consumer.connect();
await consumer.subscribe({ topic: "click.screen-events", fromBeginning: true });
await consumer.run({ eachMessage: async ({ message }) => console.log(message.value.toString()) });
```

## Quick read/write via CLI (Console 1.50+, CLI 0.11+, beta)

To inspect records or produce test data from the terminal without writing client code, use `conduktor consume` and `conduktor produce` (routes through Console's Records API under your Console RBAC):

```bash
# Read the 10 newest records (add -J for JSON lines, --from 1h, --all, -K ' => ')
conduktor consume click.screen-events --cluster prod --last 10

# Dry-run validate, then produce JSON lines (without an explicit type, Console uses the latest schema of the topic's subject when one exists)
echo '{"event":"click","id":1}' | conduktor produce click.screen-events --cluster prod -k k1 --dry-run
echo '{"event":"click","id":1}' | conduktor produce click.screen-events --cluster prod -k k1 -T
```

## Schema Registry

Gateway proxies the Kafka protocol only, not Schema Registry HTTP calls. Point `schema.registry.url` at your real Schema Registry, with its own credentials. Some platforms also run Conduktor's separate Schema Registry Proxy; ask your platform team for its URL. Interceptors that read schemas (encryption, validation) fetch them from the registry configured on the Gateway side.

## Virtual cluster isolation

When your ApplicationInstance is bound to a Virtual Cluster:

- You only see topics and consumer groups within your namespace.
- Listing topics returns only resources owned by or shared with your ApplicationInstance.
- Consumer groups must match your ownership pattern (e.g., `click.` prefix as defined in your ApplicationInstance).
- Other teams' resources are invisible to your clients -- no cross-contamination.

This isolation is enforced at the Gateway level. Your application code does not need to be aware of it.

## What Gateway does transparently

Gateway interceptors process your traffic in-flight. These are configured by the platform team and require zero changes in your application code.

### Encryption/decryption

If field-level encryption is configured (via `EncryptPlugin` or `EncryptSchemaBasedPlugin`), Gateway encrypts designated fields on produce and decrypts them on consume (via `DecryptPlugin`), for the service accounts, groups or virtual clusters the DecryptPlugin is scoped to. Your application sends and receives plaintext.

### Data masking

If `FieldLevelDataMaskingPlugin` is active and scoped to your service account, group or virtual cluster, you receive masked values for sensitive fields. This is applied at the Gateway level on consume. Your consumer code sees masked data with no indication that masking occurred -- the message structure stays the same.

### Schema validation

If a schema validation interceptor is active (e.g., `SchemaPayloadValidationPolicyPlugin`), Gateway rejects produce requests whose payload does not conform to the registered schema. Your producer receives a standard Kafka error response. Fix the payload to match the expected schema.

## Common mistakes

| Mistake | Fix |
|---|---|
| Connecting to `kafka:9092` instead of `gateway:6969` | Update `bootstrap.servers` to the Gateway endpoint |
| Using SCRAM with a local service account | Local service accounts use `PLAIN` with a Gateway token, unless the platform runs Gateway 3.21+ with `GATEWAY_FEATURE_FLAGS_SERVICE_ACCOUNTS=true` and issued SCRAM credentials |
| Consumer group name outside your ownership prefix | Use the prefix from your ApplicationInstance resources (e.g., `click.`) |
| Topic name outside your namespace | You can only produce/consume topics owned by or shared with your ApplicationInstance |
| Producer rejected with schema error | Your payload does not conform to the registered schema -- check the Schema Registry |
| Seeing masked/encrypted data | Your service account isn't in the DecryptPlugin scope, or is in a masking scope -- ask your platform team |
| `ClassNotFoundException` for `...oauthbearer.secured.OAuthBearerLoginCallbackHandler` | Kafka clients 4.x removed it: use `...oauthbearer.OAuthBearerLoginCallbackHandler` and set `org.apache.kafka.sasl.oauthbearer.allowed.urls` |
| Pointing `schema.registry.url` at Gateway | Gateway doesn't proxy Schema Registry; use the registry's own URL |
