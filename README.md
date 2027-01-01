# 🐙 OctoConv Diagram Worker

<a name="octoconv-diagram"></a>Turn a Mermaid, PlantUML or Graphviz source file into an SVG for print
or a PNG for sharing. All three renderers run locally.

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/readme/hero-mobile.svg">
    <img src="assets/readme/hero.svg" width="100%"
         alt="The Mermaid flowchart renders as an SVG with Order, Review and Ship connected from left to right.">
  </picture>
</p>

[Quick start](#quick-start) · [Formats](#supported-input) ·
[Worker setup](https://github.com/tileforge/octoconv/blob/main/deploy/standalone/README.md#choose-more-workers) · [Manifest](schema/manifest-diagram.json)

## Quick start

**Run the worker** on a Linux host or VM with Landlock ABI 3 or newer and seccomp.
From the root of a fresh [OctoConv Standalone](https://github.com/tileforge/octoconv/blob/main/deploy/standalone/README.md) checkout, run

```sh
./octoconv install --profiles diagram
```

**Existing installation.** Changing profiles can restart Core. During a
maintenance window, stop new submissions, [pause active roles](https://github.com/tileforge/octoconv/blob/main/deploy/standalone/README.md#pause-for-maintenance)
and wait for running jobs to finish. Add `diagram` to `COMPOSE_PROFILES`
in `deploy/standalone/.env`, keeping the profiles already enabled.
From `deploy/standalone`, run `(unset COMPOSE_PROFILES && docker compose up -d --build)`
so the shell does not override the saved list. Check worker sessions
and resume only the roles you paused.

The `diagram` profile shares the document quota. Check
`operations.diagram.document.pairs` in `GET /v1/formats`.

### Submit a job

**Render a Mermaid flowchart.** Start in an empty directory.
Use Bash, curl 7.76+ and a [client key](https://github.com/tileforge/octoconv/blob/main/deploy/standalone/README.md#client-access).

```bash
printf 'flowchart LR\n A[Order] --> B[Review] --> C[Ship]\n' > order.mmd
# Use a trusted host. Before entering a key, check that Core owns the
# loopback port with docker compose ps core in deploy/standalone.
# Set API_PORT to the published port if it differs from 8090.
API="http://127.0.0.1:${API_PORT:-8090}"
read -rs -p 'OctoConv API key ' OCTOCONV_API_KEY
printf 'Authorization: ApiKey %s\n' "$OCTOCONV_API_KEY" |
  curl -q --noproxy 127.0.0.1 -sS --fail-with-body "$API/v1/jobs" -H @- \
  -F operation=diagram -F target=svg -F file=@order.mmd
```

Enter the `job_id` from the response to [check the job](https://github.com/tileforge/octoconv/blob/main/docs/API.md#diagram-rendering).

```bash
read -r -p 'Job ID ' JOB_ID
printf 'Authorization: ApiKey %s\n' "$OCTOCONV_API_KEY" |
  curl -q --noproxy 127.0.0.1 -sS --fail-with-body "$API/v1/jobs/$JOB_ID" -H @-
```

Repeat the status request while the job is `queued` or `active`. If it
fails, check `error_code`. When it is `done`, open `download_url` with the
[installation CA](https://github.com/tileforge/octoconv/blob/main/deploy/standalone/README.md#client-access).
Keep the signed link private and send the API key only to Core.

**Expected result** — An SVG showing Order → Review → Ship from left to right.

## Supported input

| Source | File extensions | Renderer |
|---|---|---|
| Mermaid | `.mmd`, `.mermaid` | mmdr with mermaid-rs-renderer |
| PlantUML | `.puml`, `.plantuml` | PlantUML on a headless JVM |
| Graphviz DOT | `.dot`, `.gv` | Graphviz dot |

Choose `svg` or `png` as the target. Both accept `opts.background` set to
`white` (default) or `transparent`. Only PNG accepts `opts.scale`, an integer
of 1 (default), 2 or 3. For a transparent PNG at twice the size, reuse the
file, API address and key from [Quick start](#quick-start).

```bash
printf 'Authorization: ApiKey %s\n' "$OCTOCONV_API_KEY" |
  curl -q --noproxy 127.0.0.1 -sS --fail-with-body "$API/v1/jobs" -H @- \
  -F operation=diagram -F target=png -F file=@order.mmd \
  -F 'opts={"scale":2,"background":"transparent"}'
```

Use `GET /v1/jobs/{id}?include=operation` to see the operation name.
The worker checks syntax during rendering. Invalid input fails the job.

Use one UTF-8 diagram per file. PlantUML requires `@startuml` and `@enduml`.
Mermaid uses a native parser. Syntax and layout can differ from Mermaid.js.
Embedded assets, hyperlinks, preprocessing, scripts, remote resources and
multi-page diagrams are outside this profile. The worker limits input to
256 KiB, each side to 4096 pixels, SVG to 8 MiB and PNG to 16 MiB. Reduce
the scale or split complex diagrams if they exceed a limit.

## Runtime

The container bundles renderers and fonts. No renderer downloads packages
at runtime. The transport reuses the OctoConv Tabular [Worker Protocol v2](https://github.com/tileforge/octoconv/blob/main/docs/WORKER-PROTOCOL.md) client.
Tini reaps renderer descendants when a job is interrupted.

A separate Linux child runs each render with a private temporary directory,
Landlock, seccomp and resource limits. Only the parent sees the worker
identity. The worker filters SVG elements and presentation attributes
before returning SVG or rasterizing it with librsvg.

## Development

Use `mise run test` and `mise run lint` to check the protocol and parser.
Use `mise run integration` to build the image and exercise all six paths
in a container with networking disabled.

## License

This repository does not specify a project license.
