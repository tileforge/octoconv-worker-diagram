# OctoConv Diagram

Render one text diagram as a static SVG or PNG with a local Worker Protocol v2
client. The optional Standalone profile is `diagram`.

| Source | File extensions | Renderer |
|---|---|---|
| Mermaid | `.mmd`, `.mermaid` | mmdr with mermaid-rs-renderer |
| PlantUML | `.puml`, `.plantuml` | PlantUML on a headless JVM |
| Graphviz DOT | `.dot`, `.gv` | Graphviz dot |

## Submit a job

Enable `diagram` and check `operations.diagram.document.pairs` in
`GET /v1/formats`. The profile shares the document quota.

```sh
printf 'flowchart LR\n A[Order] --> B[Review] --> C[Ship]\n' > order.mmd
curl -H "Authorization: ApiKey $OCTOCONV_API_KEY" \
  -F operation=diagram -F target=png -F file=@order.mmd \
  -F 'opts={"scale":2,"background":"transparent"}' "$OCTOCONV_URL/v1/jobs"
```

Read `GET /v1/jobs/{id}?include=operation` and use the primary result link.
Choose `target=svg` for vector output. The background defaults to white.
PNG accepts integer scale factors 1 (default), 2 and 3.

## Supported input

Use one UTF-8 diagram per file. PlantUML requires `@startuml` and `@enduml`.
Mermaid uses a native parser. Syntax and layout can differ from Mermaid.js.
Embedded assets, hyperlinks, preprocessing, scripts, remote resources and
multi-page diagrams are outside this profile. The worker limits input to
256 KiB, each side to 4096 pixels, SVG to 8 MiB and PNG to 16 MiB. Reduce
the scale or split complex diagrams if they exceed a limit.

## Runtime

The container bundles renderers and fonts. No renderer downloads packages
at runtime. The transport reuses the OctoConv Tabular protocol client.
Tini reaps renderer descendants when a job is interrupted. A separate Linux child runs each render with a private temporary directory,
Landlock, seccomp and resource limits. Only the parent sees the worker
identity. The worker filters SVG elements and presentation attributes
before returning SVG or rasterizing it with librsvg.

## Development

Use `mise run test` and `mise run lint` to check the protocol and parser.
Use `mise run integration` to build the image and exercise all six paths
in a container with networking disabled.
