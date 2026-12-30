import os
import struct
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET

from octoconv_worker_diagram import convert
from octoconv_worker_diagram.convert import (
    MAX_INPUT,
    MAX_RESULT,
    ConversionError,
    render_diagram,
    valid_options,
)
from octoconv_worker_diagram.parse import InvalidDiagram, clean_svg, validate_source

SOURCES = {
    "mmd": "flowchart LR\n A[Проверка] --> B[Готово]",
    "puml": "@startuml\nAlice -> Bob : Проверка\n@enduml",
    "dot": 'digraph G { a[label="Проверка"]; a -> b }',
}


def render(fmt, target, opts=None, body=None):
    return render_diagram(
        (body or SOURCES[fmt]).encode(),
        fmt,
        target,
        opts or {},
        MAX_RESULT,
        time.time() + 60,
        lambda: False,
    )


class DiagramTests(unittest.TestCase):
    def test_options(self):
        for target, opts in (
            ("svg", {"scale": 2}),
            ("png", {"scale": True}),
            ("png", {"scale": 4}),
            ("svg", {"background": "any"}),
            ("png", {"style": "url"}),
        ):
            with self.subTest(opts=opts):
                self.assertFalse(valid_options("dot", target, opts))
        self.assertTrue(
            valid_options("puml", "png", {"background": "transparent", "scale": 3})
        )

    def test_reject_before_child(self):
        for contents, fmt, target in [
            (b"x" * (MAX_INPUT + 1), "mmd", "svg"),
            (b"", "dot", "png"),
            (b"x", "pdf", "svg"),
            (b"x", "puml", "pdf"),
        ]:
            with (
                self.subTest(fmt=fmt, target=target),
                self.assertRaises(ConversionError),
            ):
                render_diagram(
                    contents,
                    fmt,
                    target,
                    {},
                    MAX_RESULT,
                    time.time() + 10,
                    lambda: False,
                )

    def test_plain_text_is_not_a_resource_or_directive(self):
        for fmt, source in [
            ("mmd", "graph TD; A[Profile: user]-->B[metadata: ready]"),
            ("dot", 'digraph G { a [label="Profile: ok"]; }'),
            (
                "puml",
                "@startuml\nUser -> File : open\nFile --> User : @Endpoint\n@enduml",
            ),
        ]:
            with self.subTest(fmt=fmt):
                validate_source(fmt, source)

    def test_resource_schemes(self):
        for ref in [
            "file:///tmp/image",
            "data:image/png;base64,AAAA",
            "https://example.org",
        ]:
            with self.subTest(ref=ref), self.assertRaises(InvalidDiagram):
                validate_source("mmd", "flowchart LR; A[" + ref + "]")

    def test_no_external_resources_or_includes(self):
        for fmt, source in [
            ("mmd", 'flowchart LR\n click A "https://example.org"'),
            ("mmd", "%%{init:{}}%%\ngraph TD; A-->B"),
            ("puml", "@startuml\n!include diagram.txt\n@enduml"),
            ("puml", "@startuml\nA -> B\nnewpage\nA -> C\n@enduml"),
            ("puml", "@startuml\nA -> B\n@enduml\n@startuml\n@enduml"),
            ("dot", 'digraph {a[image="local.png"]}'),
            ("dot", 'digraph {a[label=<<IMG SRC="local.png"/>>]}'),
        ]:
            with (
                self.subTest(fmt=fmt, source=source),
                self.assertRaises(InvalidDiagram),
            ):
                validate_source(fmt, source)

    def test_fractional_viewport_uses_integral_pixel_scale(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 838.1029 188.89516"><path d="M0 0L9 9"/></svg>'
        raw, w, h = clean_svg(svg, "mmd", "white", 2)
        self.assertEqual((w, h), (1678, 378))
        root = ET.fromstring(raw)
        self.assertEqual(
            [float(v) for v in root.get("viewBox").split()][2:], [839, 189]
        )
        self.assertEqual(root[0].get("width"), "839")

    def test_svg_is_static_and_bounded(self):
        def clean(child):
            raw = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80">'
                + child
                + "</svg>"
            ).encode()
            return clean_svg(raw, "dot", "transparent", 1)[0]

        data = clean(
            '<g onload="invalid"><rect style="fill:#abcdef;stroke:#123456"/></g>'
        )
        self.assertNotIn(b"onload", data)
        self.assertIn(b'fill="#abcdef"', data)
        for child in (
            "<script/>",
            "<image/>",
            "<a/>",
            "<foreignObject/>",
            '<path fill="url(remote)"/>',
            '<path style="stroke:url(remote)"/>',
        ):
            with self.subTest(child=child), self.assertRaises(InvalidDiagram):
                clean(child)
        with self.assertRaises(OverflowError):
            clean_svg(
                b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 3000 500"><rect/></svg>',
                "dot",
                "white",
                2,
            )


@unittest.skipUnless(
    os.environ.get("DIAGRAM_INTEGRATION") == "1", "requires the Linux worker image"
)
class EngineTests(unittest.TestCase):
    def test_cancel_reaps_renderer(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "renderer.pid"
            script = root / "parser.py"
            script.write_text(
                "import subprocess,time\np=subprocess.Popen(['/usr/bin/sleep','60'])\n"
                "open('renderer.pid','w').write(str(p.pid))\ntime.sleep(60)\n"
            )
            with (
                patch.object(convert, "MODULE", script),
                self.assertRaises(ConversionError),
            ):
                convert.run_child(
                    root,
                    1024,
                    time.time() + 5,
                    lambda: marker.exists() and marker.stat().st_size > 0,
                )
            pid = int(marker.read_text())
            for _ in range(100):
                if not Path(f"/proc/{pid}").exists():
                    return
                time.sleep(0.02)
            self.fail("orphan renderer still present after cancellation")

    def test_plain_labels_render(self):
        for fmt, body in [
            ("dot", 'digraph G { a [label="Profile: ok"]; }'),
            ("mmd", 'graph TD; A["Profile: user"] --> B["metadata: ready"]'),
            (
                "puml",
                "@startuml\nUser -> File : open\nFile --> User : @Endpoint\n@enduml",
            ),
        ]:
            with self.subTest(fmt=fmt):
                self.assertIn(b"<svg", render(fmt, "svg", body=body))

    def test_all_six_pairs(self):
        for fmt in SOURCES:
            with self.subTest(fmt=fmt):
                svg = render(fmt, "svg", {"background": "transparent"})
                root = ET.fromstring(svg)
                self.assertIn("Проверка", "".join(root.itertext()))
                self.assertNotIn(b"<!DOCTYPE", svg)
                png = render(fmt, "png", {"scale": 2})
                self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                self.assertGreater(len(png), 500)
                self.assertEqual(
                    struct.unpack(">II", png[16:24]),
                    tuple(2 * int(root.get(k)) for k in ("width", "height")),
                )

    def test_bad_source_does_not_return_an_error_drawing(self):
        for fmt, body in [
            ("puml", "@startuml\nAlice -> }\n@enduml"),
            ("dot", "digraph G { a -> }"),
            ("mmd", "not a diagram"),
        ]:
            with self.subTest(fmt=fmt), self.assertRaises(ConversionError):
                render(fmt, "svg", body=body)


if __name__ == "__main__":
    unittest.main()
