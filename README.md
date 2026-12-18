<a name="readme-top" id="readme-top"></a>

<p align="center">
  <img src="https://raw.githubusercontent.com/conduktor/conduktor.io-public/main/logo/transparent.png" width="256px" alt="Conduktor" />
</p>
<h1 align="center">
    <strong>Conduktor Agent Skills</strong>
</h1>

<p align="center">
    Turn your AI coding agent into a Conduktor expert.
    <br />
    It deploys Gateway, encrypts your Kafka data, runs self-service from Git, and stops before it deletes anything.
    <br />
    <br />
    <a href="https://docs.conduktor.io/"><strong>Explore the docs »</strong></a>
    <br />
    <br />
    <a href="https://github.com/conduktor/skills/issues">Report Bug</a>
    ·
    <a href="https://github.com/conduktor/skills/issues">Request Feature</a>
    ·
    <a href="https://support.conduktor.io/">Contact support</a>
    <br />
    <br />
    <a href="https://agentskills.io/"><img alt="Agent Skills" src="https://img.shields.io/badge/Agent%20Skills-compatible-BCFE68"></a>
    ·
    <img alt="Verified against Console 1.50, Gateway 3.24, CLI 0.11, Terraform provider 1.7" src="https://img.shields.io/badge/verified-Console%201.50%20%C2%B7%20Gateway%203.24%20%C2%B7%20CLI%200.11%20%C2%B7%20Terraform%201.7-BCFE68">
    ·
    <a href="skills/conduktor/LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Apache--2.0-BCFE68"></a>
    <br />
    <br />
    <a href="https://conduktor.io/"><img src="https://img.shields.io/badge/Website-conduktor.io-192A4E?color=BCFE68" alt="conduktor.io"></a>
    ·
    <a href="https://conduktor.io/slack"><img src="https://img.shields.io/badge/Slack-Join%20Community-BCFE68?logo=slack" alt="Slack"></a>
</p>

## Install in one line

```bash
npx skills add conduktor/skills
```

Works with Claude Code, Cursor, VS Code (Copilot), Gemini CLI and [30+ other agents](https://agentskills.io) that read the [Agent Skills](https://agentskills.io/) format. Then just ask, in your own words. You don't even have to say "Conduktor": ask for a ConcentrationRule or an interceptor on a vCluster, and your agent picks the skill up.

## Ask, and your agent does the work

| You say | Your agent |
|---|---|
| "Install Conduktor" | Checks Docker, Helm and kubectl, asks whether you want a quick local test or your existing cluster, deploys with Docker Compose or Helm, waits for health, and sets up CLI auth |
| "Encrypt PII fields in my Kafka topics" | Lists your interceptors and topics with the CLI, asks which fields, writes the EncryptPlugin YAML with your Vault or KMS, and dry-runs it |
| "Set up team isolation" | Lists your virtual clusters, asks how many teams, generates the VirtualCluster, ServiceAccount and Group YAML |
| "Bootstrap self-service from our cluster" | Reads your topics and ACLs, proposes Applications, instances and policies, and scaffolds the GitHub repo from the official template |
| "I need access to the payments topic" | Finds the owning team and your ApplicationInstance, and writes the permission for the owner to approve |
| "Show me the last 10 records of orders" | Reads them through Console with `conduktor consume`, within your Console permissions |
| "Write Terraform for our Conduktor setup" | Exports what you have, writes matching HCL with `import` blocks so nothing gets recreated, and offers `terraform plan` |

## How your agent thinks with it

```mermaid
flowchart LR
    A["You ask"] --> B["SKILL.md routes the request<br/>to one playbook"]
    B --> C["Discover<br/>conduktor get, license plan"]
    C --> D["Generate YAML or HCL<br/>with your real names"]
    D --> E{"Dry-run"}
    E -->|clean| F["Apply"]
    E -->|"Deleted (dry-run)"| G["Stop and ask you"]
```

The agent loads only what the task needs. `SKILL.md` is a router of under 100 lines; each use case is a playbook with an agent workflow, exact commands and a table of common mistakes. Guardrails ride along on every change: license check first, dry-run before apply, and a hard stop when a dry-run shows a deletion you didn't ask for.

## Why generic Kafka knowledge isn't enough

An agent that only knows Apache Kafka will confidently get Conduktor wrong. These are the mistakes the skill exists to prevent:

| Without the skill, an agent | With it, your agent |
|---|---|
| invents an interceptor class name that Gateway doesn't have | uses the exact `pluginClass` registered in the current Gateway |
| writes `token: ${VAULT_TOKEN}`, so the CLI injects the secret and Gateway stores it in clear | writes `$${VAULT_TOKEN}`, so Gateway reads it from its own environment |
| applies a "harmless" change under CLI state and wipes a production topic | dry-runs with the same state and stops on `Deleted (dry-run)` |
| points Terraform at resources that already exist, ready to recreate them | generates `import` blocks and `prevent_destroy` on topics |
| builds self-service on a free Console and hits 403s | checks your plan first and tells you which feature needs which license |

## Verified by running it, then scored by AI evals

Docs drift, and so do skills. Every refresh starts from the products themselves:

- **Executed:** every CLI command runs on the current `conduktor` binary, every Gateway config goes through `docker run`, every Helm example through `helm template`, and CLI state behavior is replayed on a disposable Console.
- **Evaluated:** before a new version ships, Claude answers real requests with the old and new skill side by side, in a read-only sandbox next to competing decoy skills. Answers are graded on facts taken from the products, never from the skill's own text. Every `conduktor` command the agent writes is executed, and every HCL answer goes through `terraform validate`.
- **Regression-tested:** the safety scenarios that once deleted data, such as a topic handed over to Terraform or a metadata edit under CLI state, are replayed on every release.

## Built for two personas

| Platform engineer | Application developer |
|---|---|
| Deploy Console & Gateway (Docker, Helm, Kubernetes) | Connect to Kafka through Gateway |
| Run Gateway Community Edition | Create topics through self-service |
| Encrypt or mask Kafka data | Produce & consume, from code or the CLI |
| Enforce data quality rules | Request access to other teams' topics |
| Set up multi-tenancy with virtual clusters | |
| Apply traffic control & safeguards | |
| Automate with the CLI, GitOps and Terraform | |
| Bootstrap self-service and its CI repo | |

## Licensing

- Gateway won't start without `GATEWAY_LICENSE_KEY`. The free [Community Edition](https://www.conduktor.io/gateway/community-edition) license covers the passthrough proxy (`KAFKA_MANAGED`). Interceptors, virtual clusters and the other Gateway features need a commercial license.
- Self-service (Application, ApplicationInstance, ApplicationGroup, ResourcePolicy and the rest) needs an Enterprise Console license. A free Console still handles topics, users, groups and clusters.

Your agent checks your plan before it writes YAML, and tells you up front when a request needs a license you don't have.

## Live answers from the docs MCP server

The skill carries what an agent must never get wrong. For the long tail (every interceptor option, every API endpoint), connect the Conduktor docs MCP server so your agent can search the docs as it works:

```json
{
  "mcpServers": {
    "conduktor-docs": {
      "type": "url",
      "url": "https://docs.conduktor.io/mcp"
    }
  }
}
```

It exposes a `search_conduktor_documentation` tool that returns the matching docs content with direct links.

## Inside the skill

```
skills/conduktor/
├── SKILL.md            # Entry point: routes each request to the right file
├── references/         # Mental model, guardrails, anti-patterns, terminology
└── use-cases/
    ├── platform/       # Deploy, encrypt, multi-tenancy, GitOps, Terraform, self-service
    └── app-developer/  # Onboard, create topics, produce & consume, request access
```

## Contributing

[AGENTS.md](AGENTS.md) has the content rules, how to verify a change by running it, and the playbook for refreshing the skill after product releases. [evals/](evals/README.md) compares skill revisions on answers whose expected facts come from the products.

## License

[Apache-2.0](skills/conduktor/LICENSE)

<p align="right">(<a href="#readme-top">back to top</a>)</p>
