# SPDX-License-Identifier: Apache-2.0
"""Keep repository-relative Markdown links usable on both GitHub and Pages."""

import os
from pathlib import Path
import re

from mkdocs.exceptions import PluginError


def on_page_markdown(markdown, *, page, config, **kwargs):
    docs = Path(config.docs_dir)
    ref = os.environ.get("SAOS_SOURCE_REF", "main")

    def source_link(match):
        path = (Path(page.file.abs_src_path).parent / match[1]).resolve()
        if path.is_relative_to(docs):
            return match[0]  # MkDocs handles links between guides.
        if not path.is_relative_to(docs.parent) or not path.is_file():
            raise PluginError(f"{page.file.src_uri}: invalid repository link {match[1]}")
        name = path.relative_to(docs.parent).as_posix()
        return f"]({config.repo_url.rstrip('/')}/blob/{ref}/{name})"

    return re.sub(r"\]\((\.\./[^\s)]+)\)", source_link, markdown)
