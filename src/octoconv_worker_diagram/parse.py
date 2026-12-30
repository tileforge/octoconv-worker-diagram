"""Render one diagram inside a per-job Linux sandbox."""

import json
import math
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

MAX_EDGE = 4096
MAX_SVG = 8 << 20
NS = "http://www.w3.org/2000/svg"
ALLOWED = {
    "svg",
    "defs",
    "desc",
    "title",
    "g",
    "path",
    "text",
    "tspan",
    "circle",
    "ellipse",
    "line",
    "rect",
    "polygon",
    "polyline",
    "marker",
    "clipPath",
    "linearGradient",
    "radialGradient",
    "stop",
}
ATTRS = {
    "id",
    "viewBox",
    "x",
    "y",
    "dx",
    "dy",
    "x1",
    "y1",
    "x2",
    "y2",
    "width",
    "height",
    "d",
    "points",
    "rx",
    "ry",
    "r",
    "cx",
    "cy",
    "fx",
    "fy",
    "offset",
    "textLength",
    "lengthAdjust",
    "transform",
    "preserveAspectRatio",
    "refX",
    "refY",
    "markerUnits",
    "markerWidth",
    "markerHeight",
    "orient",
    "gradientUnits",
    "gradientTransform",
    "clipPathUnits",
}
STYLE = {
    "fill",
    "stroke",
    "color",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-width",
    "stroke-miterlimit",
    "stroke-dasharray",
    "stroke-dashoffset",
    "stroke-opacity",
    "fill-rule",
    "fill-opacity",
    "opacity",
    "stop-color",
    "stop-opacity",
    "clip-rule",
    "text-anchor",
    "text-decoration",
    "dominant-baseline",
    "alignment-baseline",
    "font-family",
    "font-size",
    "font-weight",
    "font-style",
    "letter-spacing",
    "marker-start",
    "marker-mid",
    "marker-end",
    "clip-path",
}


class InvalidDiagram(ValueError):
    pass


def validate_source(source, text):
    if not text.strip() or "\0" in text:
        raise InvalidDiagram()
    # No linked files, interactive markup or preprocessing in this profile.
    if re.search(
        r"(?i)\b(?:https?://|file:/|data:[\w.+-]+/[\w.+-]+[;,]|javascript:)|<\s*(?:img|image|script|iframe|foreignObject)\b",
        text,
    ):
        raise InvalidDiagram()
    if source == "puml":
        if (
            not re.fullmatch(r"(?is)@startuml[ \t]*\r?\n.*\n[ \t]*@enduml", text)
            or len(re.findall(r"(?im)^[ \t]*@(?:start|end)uml\b", text)) != 2
            or re.search(r"(?im)^\s*!|\[\[|%\w+\s*\(|^\s*newpage\b", text)
        ):
            raise InvalidDiagram()
    elif source == "dot":
        if re.search(
            r'(?i)\b(?:image|imagepath|shapefile|stylesheet|href|url|fontpath)\b"?\s*=',
            text,
        ):
            raise InvalidDiagram()
    elif source == "mmd":
        if re.search(r"(?im)^\s*---|%%\s*\{|(?:^|;)\s*click\s", text):
            raise InvalidDiagram()
    else:
        raise InvalidDiagram()


def command(args, body, destination):
    # File size is bounded by RLIMIT_FSIZE. Never return renderer diagnostics,
    # which can contain source text, to the protocol client.
    with destination.open("xb") as stream:
        subprocess.run(
            args,
            input=body,
            stdout=stream,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=35,
        )


def render_svg(source, text):
    validate_source(source, text)
    if source == "mmd":
        import mmdr

        return mmdr.render(text, backend="mermaid-rs-renderer").svg().encode()
    if source == "dot":
        args = [
            "/usr/bin/dot",
            "-Tsvg",
            "-Gbgcolor=transparent",
            "-Nfontname=DejaVu Sans",
            "-Efontname=DejaVu Sans",
        ]
    else:
        args = [
            "/usr/bin/java",
            "-Xms16m",
            "-Xmx384m",
            "-XX:+UseSerialGC",
            "-XX:ActiveProcessorCount=2",
            "-XX:MaxMetaspaceSize=192m",
            "-XX:CompressedClassSpaceSize=64m",
            "-XX:ReservedCodeCacheSize=64m",
            "-XX:-UsePerfData",
            "-Djava.awt.headless=true",
            "-DPLANTUML_SECURITY_PROFILE=SANDBOX",
            "-Djava.io.tmpdir=" + str(Path.cwd()),
            "-jar",
            "/opt/diagram/plantuml.jar",
            "-pipe",
            "-charset",
            "UTF-8",
            "-tsvg",
            "-nometadata",
            "-failfast2",
            "-SbackgroundColor=transparent",
        ]
    dest = Path("render.svg")
    command(args, text.encode(), dest)
    if dest.stat().st_size > MAX_SVG:
        raise OverflowError()
    return dest.read_bytes()


def safe_paint(value):
    # Accept only plain presentation values and local paint servers.
    return bool(
        re.fullmatch(r"url\(#[\w.-]+\)", value)
        or re.fullmatch(r"(?:rgb|rgba|hsl|hsla)\([0-9.,% +\-]+\)", value, re.IGNORECASE)
        or re.fullmatch(r"""[\w., #%'"-]+""", value)
    )


def clean_svg(raw, source, background, scale):
    from defusedxml import ElementTree as safe

    if not raw or len(raw) > MAX_SVG:
        raise OverflowError()
    if source == "dot":
        raw = re.sub(
            rb'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN"\s+"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">',
            b"",
            raw,
            count=1,
        )
    root = safe.fromstring(raw, forbid_dtd=True)
    if root.tag != "{" + NS + "}svg":
        raise InvalidDiagram()
    x, y, w, h = (float(t) for t in root.attrib["viewBox"].replace(",", " ").split())
    if not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0:
        raise InvalidDiagram()
    # PNG scale is relative to the exported SVG's integral viewport.
    width, height = math.ceil(w) * scale, math.ceil(h) * scale
    if max(width, height) > MAX_EDGE:
        raise OverflowError()
    count = 0
    for node in root.iter():
        count += 1
        if count > 50000:
            raise OverflowError()
        if (
            not node.tag.startswith("{" + NS + "}")
            or node.tag.split("}")[-1] not in ALLOWED
        ):
            raise InvalidDiagram()
        attrs = dict(node.attrib)
        node.attrib.clear()
        for declaration in attrs.pop("style", "").split(";"):
            prop, sep, value = declaration.partition(":")
            if sep and prop.strip() in STYLE:
                attrs[prop.strip()] = value.strip()
        for key, value in attrs.items():
            if key in ATTRS:
                node.set(key, value)
            elif key in STYLE:
                if not safe_paint(value):
                    raise InvalidDiagram()
                node.set(key, value)
    if count < 2:
        raise InvalidDiagram()
    # Mermaid emits an opaque full-page rect under its nodes. Remove only
    # that background so users can also export transparent diagrams.
    if source == "mmd" and len(root) and root[0].tag == "{" + NS + "}rect":
        rect = root[0]
        if all(
            float(rect.get(k, "0")) == v
            for k, v in zip(("x", "y", "width", "height"), (x, y, w, h))
        ):
            root.remove(rect)
    # Let the integral canvas span the entire image. With fractional
    # Mermaid bounds, preserveAspectRatio would leave sub-pixel alpha
    # strips along the borders of nominally opaque drawings.
    w, h = math.ceil(w), math.ceil(h)
    root.set("viewBox", f"{x} {y} {w} {h}")
    if background == "white":
        root.insert(
            0,
            ET.Element(
                "{" + NS + "}rect",
                {
                    "x": str(x),
                    "y": str(y),
                    "width": str(w),
                    "height": str(h),
                    "fill": "#ffffff",
                },
            ),
        )
    root.set("width", str(width))
    root.set("height", str(height))
    ET.register_namespace("", NS)
    data = ET.tostring(root, encoding="utf-8")
    if len(data) > MAX_SVG:
        raise OverflowError()
    return data, width, height


def transform(body, source, target, opts, output):
    text = body.decode("utf-8-sig").strip()
    svg, w, h = clean_svg(
        render_svg(source, text),
        source,
        opts.get("background", "white"),
        opts.get("scale", 1),
    )
    if target == "svg":
        output.write_bytes(svg)
        return
    if target != "png":
        raise InvalidDiagram()
    command(["/usr/bin/rsvg-convert", "-w", str(w), "-h", str(h)], svg, output)
    with output.open("rb") as stream:
        header = stream.read(24)
    if (
        not header.startswith(b"\x89PNG\r\n\x1a\n")
        or int.from_bytes(header[16:20], "big") != w
        or int.from_bytes(header[20:24], "big") != h
    ):
        raise InvalidDiagram()


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from isolate import confine

    try:
        confine()
    except (OSError, RuntimeError):
        return 72
    limit = int(sys.argv[1])
    source, target, opts = json.loads(Path("options").read_text())
    out = Path("result")
    try:
        transform(Path("source").read_bytes(), source, target, opts, out)
    except OverflowError:
        return 73
    except (ValueError, ET.ParseError, subprocess.CalledProcessError):
        return 74
    return 0 if 0 < out.stat().st_size <= limit else 73


if __name__ == "__main__":
    sys.exit(main())
